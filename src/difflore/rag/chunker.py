"""Semantic code and document chunker backed by Tree-sitter with text fallback."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tree_sitter import Node

from difflore.rag.filters import detect_language, is_test_file
from difflore.rag.parsers import create_parser

DEFAULT_FALLBACK_MAX_LINES = 120
DEFAULT_FALLBACK_OVERLAP_LINES = 20


def get_chunking_config(
    *,
    fallback_max_lines: int = DEFAULT_FALLBACK_MAX_LINES,
    fallback_overlap_lines: int = DEFAULT_FALLBACK_OVERLAP_LINES,
) -> dict[str, Any]:
    """Return canonical chunking configuration for experiment fingerprinting."""
    return {
        "strategy": "tree_sitter_with_text_fallback",
        "fallback_max_lines": fallback_max_lines,
        "fallback_overlap_lines": fallback_overlap_lines,
    }


@dataclass(frozen=True)
class ChunkCandidate:
    """In-memory semantic or fallback chunk extracted from a single file."""

    symbol_name: str
    symbol_type: str
    language: str
    start_line: int
    end_line: int
    content: str
    imports: list[str] = field(default_factory=list)
    related_symbols: list[str] = field(default_factory=list)
    parent_index: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def _node_text(source_bytes: bytes, node: Node) -> str:
    return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _extract_identifier(source_bytes: bytes, node: Node) -> str:
    for child in node.children:
        if child.type in {"identifier", "property_identifier", "type_identifier"}:
            return _node_text(source_bytes, child)
    return node.type


def _unwrap_decorated(node: Node) -> Node:
    if node.type == "decorated_definition":
        for child in node.children:
            if child.type in {"function_definition", "class_definition"}:
                return child
    return node


def _chunk_python(
    rel_path: Path,
    source_bytes: bytes,
    root: Node,
    *,
    is_test: bool,
) -> list[ChunkCandidate]:
    imports: list[str] = []
    top_symbols: list[str] = []
    chunks: list[ChunkCandidate] = []

    for child in root.children:
        if child.type in {"import_statement", "import_from_statement"}:
            imports.append(_node_text(source_bytes, child).strip())

    for child in root.children:
        target = _unwrap_decorated(child)
        if target.type in {"function_definition", "class_definition"}:
            top_symbols.append(_extract_identifier(source_bytes, target))

    for child in root.children:
        target = _unwrap_decorated(child)
        if target.type == "function_definition":
            name = _extract_identifier(source_bytes, target)
            chunks.append(
                ChunkCandidate(
                    symbol_name=name,
                    symbol_type="test" if is_test and name.startswith("test_") else "function",
                    language="python",
                    start_line=child.start_point.row + 1,
                    end_line=child.end_point.row + 1,
                    content=_node_text(source_bytes, child),
                    imports=list(imports),
                    related_symbols=[s for s in top_symbols if s != name],
                    metadata={"is_test": is_test, "strategy": "tree_sitter"},
                )
            )
        elif target.type == "class_definition":
            class_name = _extract_identifier(source_bytes, target)
            class_idx = len(chunks)
            method_names: list[str] = []
            body = target.child_by_field_name("body")
            if body is not None:
                for stmt in body.children:
                    stmt_target = _unwrap_decorated(stmt)
                    if stmt_target.type == "function_definition":
                        method_names.append(_extract_identifier(source_bytes, stmt_target))

            chunks.append(
                ChunkCandidate(
                    symbol_name=class_name,
                    symbol_type="class",
                    language="python",
                    start_line=child.start_point.row + 1,
                    end_line=child.end_point.row + 1,
                    content=_node_text(source_bytes, child),
                    imports=list(imports),
                    related_symbols=method_names + [s for s in top_symbols if s != class_name],
                    metadata={"is_test": is_test, "strategy": "tree_sitter"},
                )
            )

            if body is not None:
                for stmt in body.children:
                    stmt_target = _unwrap_decorated(stmt)
                    if stmt_target.type == "function_definition":
                        method_name = _extract_identifier(source_bytes, stmt_target)
                        chunks.append(
                            ChunkCandidate(
                                symbol_name=f"{class_name}.{method_name}",
                                symbol_type=(
                                    "test"
                                    if is_test and method_name.startswith("test_")
                                    else "method"
                                ),
                                language="python",
                                start_line=stmt.start_point.row + 1,
                                end_line=stmt.end_point.row + 1,
                                content=_node_text(source_bytes, stmt),
                                imports=list(imports),
                                related_symbols=[class_name]
                                + [m for m in method_names if m != method_name],
                                parent_index=class_idx,
                                metadata={"is_test": is_test, "strategy": "tree_sitter"},
                            )
                        )

    if not chunks:
        text = source_bytes.decode("utf-8", errors="replace")
        line_count = max(1, len(text.splitlines()))
        chunks.append(
            ChunkCandidate(
                symbol_name=rel_path.stem,
                symbol_type="test" if is_test else "module",
                language="python",
                start_line=1,
                end_line=line_count,
                content=text,
                imports=imports,
                metadata={"is_test": is_test, "strategy": "tree_sitter_module"},
            )
        )
    elif b"APIRouter" in source_bytes or b"include_router" in source_bytes:
        text = source_bytes.decode("utf-8", errors="replace")
        line_count = max(1, len(text.splitlines()))
        chunks.append(
            ChunkCandidate(
                symbol_name=rel_path.stem,
                symbol_type="module",
                language="python",
                start_line=1,
                end_line=line_count,
                content=text,
                imports=list(imports),
                metadata={"is_test": is_test, "strategy": "tree_sitter_router_module"},
            )
        )
    return chunks


def _chunk_js_ts(
    rel_path: Path,
    language: str,
    source_bytes: bytes,
    root: Node,
    *,
    is_test: bool,
) -> list[ChunkCandidate]:
    imports: list[str] = []
    chunks: list[ChunkCandidate] = []
    top_symbols: list[str] = []

    for child in root.children:
        if child.type == "import_statement":
            imports.append(_node_text(source_bytes, child).strip())

    def _visit_top(node: Node, outer_node: Node) -> None:
        if node.type == "function_declaration":
            name = _extract_identifier(source_bytes, node)
            top_symbols.append(name)
            chunks.append(
                ChunkCandidate(
                    symbol_name=name,
                    symbol_type="test" if is_test else "function",
                    language=language,
                    start_line=outer_node.start_point.row + 1,
                    end_line=outer_node.end_point.row + 1,
                    content=_node_text(source_bytes, outer_node),
                    imports=list(imports),
                    metadata={"is_test": is_test, "strategy": "tree_sitter"},
                )
            )
        elif node.type == "class_declaration":
            class_name = _extract_identifier(source_bytes, node)
            top_symbols.append(class_name)
            class_idx = len(chunks)
            chunks.append(
                ChunkCandidate(
                    symbol_name=class_name,
                    symbol_type="class",
                    language=language,
                    start_line=outer_node.start_point.row + 1,
                    end_line=outer_node.end_point.row + 1,
                    content=_node_text(source_bytes, outer_node),
                    imports=list(imports),
                    metadata={"is_test": is_test, "strategy": "tree_sitter"},
                )
            )
            body = node.child_by_field_name("body")
            if body is not None:
                for member in body.children:
                    if member.type == "method_definition":
                        method_name = _extract_identifier(source_bytes, member)
                        chunks.append(
                            ChunkCandidate(
                                symbol_name=f"{class_name}.{method_name}",
                                symbol_type="method",
                                language=language,
                                start_line=member.start_point.row + 1,
                                end_line=member.end_point.row + 1,
                                content=_node_text(source_bytes, member),
                                imports=list(imports),
                                related_symbols=[class_name],
                                parent_index=class_idx,
                                metadata={"is_test": is_test, "strategy": "tree_sitter"},
                            )
                        )
        elif node.type == "lexical_declaration":
            for decl in node.children:
                if decl.type == "variable_declarator":
                    val = decl.child_by_field_name("value")
                    if val is not None and val.type in {"arrow_function", "function_expression"}:
                        name = _extract_identifier(source_bytes, decl)
                        top_symbols.append(name)
                        chunks.append(
                            ChunkCandidate(
                                symbol_name=name,
                                symbol_type="test" if is_test else "function",
                                language=language,
                                start_line=outer_node.start_point.row + 1,
                                end_line=outer_node.end_point.row + 1,
                                content=_node_text(source_bytes, outer_node),
                                imports=list(imports),
                                metadata={"is_test": is_test, "strategy": "tree_sitter"},
                            )
                        )

    for child in root.children:
        if child.type == "export_statement":
            decl = child.child_by_field_name("declaration")
            if decl is not None:
                _visit_top(decl, child)
        else:
            _visit_top(child, child)

    if not chunks:
        text = source_bytes.decode("utf-8", errors="replace")
        line_count = max(1, len(text.splitlines()))
        chunks.append(
            ChunkCandidate(
                symbol_name=rel_path.stem,
                symbol_type="test" if is_test else "module",
                language=language,
                start_line=1,
                end_line=line_count,
                content=text,
                imports=imports,
                metadata={"is_test": is_test, "strategy": "tree_sitter_module"},
            )
        )
    else:
        for idx, chunk in enumerate(chunks):
            if not chunk.related_symbols:
                chunks[idx] = ChunkCandidate(
                    symbol_name=chunk.symbol_name,
                    symbol_type=chunk.symbol_type,
                    language=chunk.language,
                    start_line=chunk.start_line,
                    end_line=chunk.end_line,
                    content=chunk.content,
                    imports=chunk.imports,
                    related_symbols=[s for s in top_symbols if s != chunk.symbol_name],
                    parent_index=chunk.parent_index,
                    metadata=chunk.metadata,
                )
    return chunks


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


def _extract_markdown_heading(source_bytes: bytes, section_node: Node) -> tuple[int, str] | None:
    """Return (level, title) from the direct heading child of a Tree-sitter Markdown section."""
    for child in section_node.children:
        if child.type == "atx_heading":
            level = 1
            title = ""
            for sub in child.children:
                if sub.type.startswith("atx_h") and sub.type.endswith("_marker"):
                    level = int(sub.type[5])
                elif sub.type == "inline":
                    title = _node_text(source_bytes, sub).strip()
            if not title:
                title = _node_text(source_bytes, child).lstrip("# ").strip()
            return level, title
        if child.type == "setext_heading":
            level = 1
            title = ""
            for sub in child.children:
                if sub.type == "setext_h2_underline":
                    level = 2
                elif sub.type == "setext_h1_underline":
                    level = 1
                elif sub.type == "paragraph":
                    title = _node_text(source_bytes, sub).strip()
            return level, title
    return None


def _chunk_markdown_tree(
    rel_path: Path,
    source_bytes: bytes,
    root: Node,
) -> list[ChunkCandidate]:
    """Chunk Markdown using Tree-sitter section nodes, preserving real heading hierarchy."""
    lines = source_bytes.decode("utf-8", errors="replace").splitlines()
    if not lines:
        return []

    chunks: list[ChunkCandidate] = []

    def _visit_section(
        sec_node: Node,
        parent_idx: int | None,
        next_sibling_row: int | None = None,
    ) -> None:
        heading = _extract_markdown_heading(source_bytes, sec_node)
        child_sections = [c for c in sec_node.children if c.type == "section"]
        start_line = sec_node.start_point.row + 1
        if child_sections:
            end_line = child_sections[0].start_point.row
        else:
            raw_end = (
                sec_node.end_point.row
                if sec_node.end_point.column == 0
                else sec_node.end_point.row + 1
            )
            if next_sibling_row is not None:
                raw_end = min(raw_end, next_sibling_row)
            end_line = min(len(lines), raw_end)
        # Trim trailing blank lines at section boundary
        while end_line > start_line and not lines[end_line - 1].strip():
            end_line -= 1

        content = "\n".join(lines[start_line - 1 : end_line]).strip()
        cur_idx = parent_idx
        if content:
            if heading is not None:
                level, title = heading
                strategy = "tree_sitter_markdown"
            else:
                level, title = 0, f"{rel_path.stem} (preamble)"
                strategy = "tree_sitter_markdown"
            cur_idx = len(chunks)
            chunks.append(
                ChunkCandidate(
                    symbol_name=(title or rel_path.stem)[:256],
                    symbol_type="section",
                    language="markdown",
                    start_line=start_line,
                    end_line=end_line,
                    content=content,
                    parent_index=parent_idx,
                    metadata={"level": level, "strategy": strategy},
                )
            )
        for idx, sub_sec in enumerate(child_sections):
            sub_next = (
                child_sections[idx + 1].start_point.row
                if idx + 1 < len(child_sections)
                else next_sibling_row
            )
            _visit_section(sub_sec, cur_idx, sub_next)

    top_sections = [c for c in root.children if c.type == "section"]
    for idx, sec in enumerate(top_sections):
        next_row = top_sections[idx + 1].start_point.row if idx + 1 < len(top_sections) else None
        _visit_section(sec, None, next_row)

    return chunks


def _chunk_markdown_fallback(rel_path: Path, text: str) -> list[ChunkCandidate]:
    """Fence-aware Markdown heading scanner used only if Tree-sitter Markdown is unavailable."""
    lines = text.splitlines()
    if not lines:
        return []

    sections: list[tuple[int, str, int, int]] = []
    heading_positions: list[tuple[int, int, str]] = []
    in_fence = False
    for idx, line in enumerate(lines, start=1):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _HEADING_RE.match(line)
        if match:
            heading_positions.append((idx, len(match.group(1)), match.group(2).strip()))

    if not heading_positions:
        return [
            ChunkCandidate(
                symbol_name=rel_path.stem,
                symbol_type="section",
                language="markdown",
                start_line=1,
                end_line=len(lines),
                content=text,
                metadata={"level": 0, "strategy": "markdown_document"},
            )
        ]

    if heading_positions[0][0] > 1:
        end = heading_positions[0][0] - 1
        sections.append((0, f"{rel_path.stem} (preamble)", 1, end))

    for i, (start, level, title) in enumerate(heading_positions):
        end = heading_positions[i + 1][0] - 1 if i + 1 < len(heading_positions) else len(lines)
        sections.append((level, title, start, end))

    chunks: list[ChunkCandidate] = []
    level_stack: list[tuple[int, int]] = []
    for level, title, start, end in sections:
        content = "\n".join(lines[start - 1 : end]).strip()
        if not content:
            continue
        while level_stack and level_stack[-1][0] >= level:
            level_stack.pop()
        parent_idx = level_stack[-1][1] if level_stack and level > 0 else None
        cur_idx = len(chunks)
        chunks.append(
            ChunkCandidate(
                symbol_name=title[:256],
                symbol_type="section",
                language="markdown",
                start_line=start,
                end_line=end,
                content=content,
                parent_index=parent_idx,
                metadata={"level": level, "strategy": "markdown_headings"},
            )
        )
        if level > 0:
            level_stack.append((level, cur_idx))
    return chunks


def _chunk_json_or_yaml(
    rel_path: Path,
    language: str,
    source_bytes: bytes,
    root: Node,
) -> list[ChunkCandidate]:
    text = source_bytes.decode("utf-8", errors="replace")
    is_api_spec = False
    if language == "json":
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict) and ("openapi" in parsed or "swagger" in parsed):
                is_api_spec = True
        except Exception:
            pass
    elif language == "yaml":
        first_lines = "\n".join(text.splitlines()[:25])
        if re.search(r"^(openapi|swagger)\s*:", first_lines, flags=re.MULTILINE):
            is_api_spec = True

    symbol_type = "api_spec" if is_api_spec else "config"
    chunks: list[ChunkCandidate] = []

    pair_nodes: list[Node] = []
    if language == "json":
        for child in root.children:
            if child.type == "object":
                pair_nodes = [c for c in child.children if c.type == "pair"]
                break
    elif language == "yaml":
        for doc in root.children:
            if doc.type == "document":
                for node in doc.children:
                    if node.type == "block_node":
                        for mapping in node.children:
                            if mapping.type == "block_mapping":
                                pair_nodes.extend(
                                    c for c in mapping.children if c.type == "block_mapping_pair"
                                )

    for pair in pair_nodes:
        key_node = pair.child_by_field_name("key")
        key_name = _node_text(source_bytes, key_node).strip("\"' ") if key_node else pair.type
        chunks.append(
            ChunkCandidate(
                symbol_name=key_name[:256],
                symbol_type=symbol_type,
                language=language,
                start_line=pair.start_point.row + 1,
                end_line=pair.end_point.row + 1,
                content=_node_text(source_bytes, pair),
                metadata={"is_api_spec": is_api_spec, "strategy": "tree_sitter_structured"},
            )
        )

    if not chunks:
        line_count = max(1, len(text.splitlines()))
        chunks.append(
            ChunkCandidate(
                symbol_name=rel_path.name,
                symbol_type=symbol_type,
                language=language,
                start_line=1,
                end_line=line_count,
                content=text,
                metadata={"is_api_spec": is_api_spec, "strategy": "structured_fallback"},
            )
        )
    return chunks


def chunk_text_fallback(
    rel_path: Path,
    text: str,
    *,
    language: str,
    max_lines: int = 120,
    overlap_lines: int = 20,
    is_test: bool = False,
) -> list[ChunkCandidate]:
    """Line-windowed text chunker used for unsupported files or parse fallbacks."""
    lines = text.splitlines()
    if not lines:
        return []

    step = max(1, max_lines - overlap_lines)
    chunks: list[ChunkCandidate] = []
    start = 0
    part = 1
    while start < len(lines):
        end = min(len(lines), start + max_lines)
        snippet = "\n".join(lines[start:end])
        chunks.append(
            ChunkCandidate(
                symbol_name=f"{rel_path.name}#part{part}"
                if len(lines) > max_lines
                else rel_path.name,
                symbol_type="test"
                if is_test
                else ("config" if language in {"toml", "ini"} else "text"),
                language=language,
                start_line=start + 1,
                end_line=end,
                content=snippet,
                metadata={"is_test": is_test, "strategy": "text_fallback"},
            )
        )
        if end >= len(lines):
            break
        start += step
        part += 1
    return chunks


def chunk_file(
    rel_path: Path,
    content_bytes: bytes,
    *,
    fallback_max_lines: int = DEFAULT_FALLBACK_MAX_LINES,
    fallback_overlap_lines: int = DEFAULT_FALLBACK_OVERLAP_LINES,
) -> list[ChunkCandidate]:
    """Parse and semantically chunk a file, falling back safely to text windows."""
    language = detect_language(rel_path)
    test_file = is_test_file(rel_path)
    text = content_bytes.decode("utf-8", errors="replace")
    if not text.strip():
        return []

    if language == "markdown":
        parser = create_parser("markdown")
        if parser is not None:
            tree = parser.parse(content_bytes)
            md_chunks = _chunk_markdown_tree(rel_path, content_bytes, tree.root_node)
            if md_chunks:
                return md_chunks
        md_chunks = _chunk_markdown_fallback(rel_path, text)
        if md_chunks:
            return md_chunks

    if language in {"python", "javascript", "typescript", "tsx", "json", "yaml"}:
        parser = create_parser(language)
        if parser is not None:
            tree = parser.parse(content_bytes)
            root = tree.root_node
            if language == "python":
                return _chunk_python(rel_path, content_bytes, root, is_test=test_file)
            if language in {"javascript", "typescript", "tsx"}:
                return _chunk_js_ts(rel_path, language, content_bytes, root, is_test=test_file)
            if language in {"json", "yaml"}:
                return _chunk_json_or_yaml(rel_path, language, content_bytes, root)

    return chunk_text_fallback(
        rel_path,
        text,
        language=language,
        max_lines=fallback_max_lines,
        overlap_lines=fallback_overlap_lines,
        is_test=test_file,
    )
