"""Repository API route, schema, symbol-test-doc linking, and staleness discovery (M7)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

_ROUTER_PREFIX_RE = re.compile(
    r"""APIRouter\([^)]*prefix\s*=\s*["']([^"']+)["']""",
    re.DOTALL,
)
_INCLUDE_ROUTER_RE = re.compile(
    r"""([A-Za-z_][A-Za-z0-9_]*)\.include_router\(\s*([A-Za-z_][A-Za-z0-9_.]*)([^)]*)\)""",
    re.DOTALL,
)
_PREFIX_KWARG_RE = re.compile(r"""prefix\s*=\s*["']([^"']+)["']""")
_FROM_IMPORT_RE = re.compile(
    r"""^\s*from\s+([A-Za-z0-9_.]+)\s+import\s+([^\n]+)$""",
    re.MULTILINE,
)
_PY_ROUTE_DECORATOR_RE = re.compile(
    r"""@([A-Za-z_][A-Za-z0-9_]*)\.(get|post|put|patch|delete|options|head)\(\s*["']([^"']+)["']([^)]*)\)""",
    re.IGNORECASE | re.DOTALL,
)
_RESPONSE_MODEL_RE = re.compile(r"""response_model\s*=\s*([A-Za-z_][A-Za-z0-9_]*)""")
_PY_DEF_RE = re.compile(r"""(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(""")
_JS_ROUTE_RE = re.compile(
    r"""(?:app|router)\.(get|post|put|patch|delete)\(\s*["']([^"']+)["']""",
    re.IGNORECASE,
)
_PY_SCHEMA_CLASS_RE = re.compile(
    r"""class\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*(?:BaseModel|BaseSettings|TypedDict)\s*\)\s*:"""
)
_PY_DATACLASS_RE = re.compile(r"""@dataclass(?:\([^)]*\))?\s+class\s+([A-Za-z_][A-Za-z0-9_]*)\b""")
_TS_INTERFACE_RE = re.compile(r"""(?:export\s+)?interface\s+([A-Za-z_][A-Za-z0-9_]*)\s*\{""")
_PY_FIELD_RE = re.compile(r"""^\s{4}([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([^=\n#]+)""")
_MD_HEADING_RE = re.compile(r"""^(#{1,6})\s+(.+?)\s*$""", re.MULTILINE)
_DOC_METHOD_PATH_RE = re.compile(
    r"""\b(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+`?(/[A-Za-z0-9_./{}-]+)`?"""
)
_DOC_TABLE_ROUTE_RE = re.compile(
    r"""\|\s*`?(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)`?\s*\|\s*`?(/[A-Za-z0-9_./{}-]+)`?\s*\|""",
    re.IGNORECASE,
)

_DOC_EXTENSIONS = {".md", ".mdx", ".rst", ".txt"}
_EXACT_DOC_BASENAMES = {"readme", "changelog", "contributing", "license"}


@dataclass(frozen=True)
class DiscoveredRoute:
    """API route discovered from indexed repository source files."""

    method: str
    path: str
    full_path: str
    handler_name: str
    response_model: str | None
    file_path: str
    start_line: int


@dataclass(frozen=True)
class DiscoveredSchema:
    """Request/response or data schema discovered in source files."""

    name: str
    kind: str
    fields: list[str]
    file_path: str
    start_line: int


@dataclass(frozen=True)
class SymbolLink:
    """Links an implementation symbol to referencing tests and documentation."""

    symbol_name: str
    symbol_type: str
    file_path: str
    start_line: int
    test_refs: list[str] = field(default_factory=list)
    doc_refs: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DocFileSummary:
    """Summary of an existing documentation file and its headings."""

    file_path: str
    headings: list[str]
    mentioned_routes: list[str]


@dataclass(frozen=True)
class DocumentationDiscoveryReport:
    """Structured discovery and staleness report for `/docs`."""

    routes: list[DiscoveredRoute] = field(default_factory=list)
    schemas: list[DiscoveredSchema] = field(default_factory=list)
    symbol_links: list[SymbolLink] = field(default_factory=list)
    existing_doc_files: list[DocFileSummary] = field(default_factory=list)
    missing_routes: list[str] = field(default_factory=list)
    stale_routes: list[str] = field(default_factory=list)
    missing_schemas: list[str] = field(default_factory=list)
    missing_sections: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize discovery report into JSON-compatible dict."""
        return {
            "routes": [
                {
                    "method": r.method,
                    "path": r.path,
                    "full_path": r.full_path,
                    "handler_name": r.handler_name,
                    "response_model": r.response_model,
                    "file_path": r.file_path,
                    "start_line": r.start_line,
                }
                for r in self.routes
            ],
            "schemas": [
                {
                    "name": s.name,
                    "kind": s.kind,
                    "fields": s.fields,
                    "file_path": s.file_path,
                    "start_line": s.start_line,
                }
                for s in self.schemas
            ],
            "symbol_links": [
                {
                    "symbol_name": link.symbol_name,
                    "symbol_type": link.symbol_type,
                    "file_path": link.file_path,
                    "start_line": link.start_line,
                    "test_refs": link.test_refs,
                    "doc_refs": link.doc_refs,
                }
                for link in self.symbol_links
            ],
            "existing_doc_files": [
                {
                    "file_path": d.file_path,
                    "headings": d.headings,
                    "mentioned_routes": d.mentioned_routes,
                }
                for d in self.existing_doc_files
            ],
            "missing_routes": self.missing_routes,
            "stale_routes": self.stale_routes,
            "missing_schemas": self.missing_schemas,
            "missing_sections": self.missing_sections,
        }


def is_doc_file(file_path: str) -> bool:
    """Return True only if path is a documentation file (never arbitrary .py/.ts source)."""
    pure = PurePosixPath(file_path)
    if pure.suffix.lower() in _DOC_EXTENSIONS:
        return True
    if pure.suffix == "" and pure.name.lower() in _EXACT_DOC_BASENAMES:
        return True
    return False


def is_test_file(file_path: str) -> bool:
    """Return True if path belongs to a test suite."""
    pure = PurePosixPath(file_path)
    lower_parts = [part.lower() for part in pure.parts]
    lower_name = pure.name.lower()
    return (
        "tests" in lower_parts
        or "test" in lower_parts
        or lower_name.startswith("test_")
        or "_test." in lower_name
        or ".test." in lower_name
        or ".spec." in lower_name
    )


def reconstruct_files_from_chunks(chunks: Sequence[Any]) -> dict[str, str]:
    """Reconstruct line-accurate file text from indexed CodeChunk line ranges."""
    grouped: dict[str, list[Any]] = {}
    for chunk in chunks:
        grouped.setdefault(chunk.file_path, []).append(chunk)

    reconstructed: dict[str, str] = {}
    for fp, file_chunks in grouped.items():
        # Place larger/parent chunks first and narrower/child chunks after so lines align cleanly.
        ordered = sorted(
            file_chunks,
            key=lambda c: (
                c.start_line,
                -(c.end_line - c.start_line),
                getattr(c, "chunk_index", 0),
            ),
        )
        max_line = max(
            max(c.end_line, c.start_line + len(c.content.splitlines()) - 1) for c in ordered
        )
        lines = [""] * max(1, max_line)
        for chunk in ordered:
            chunk_lines = chunk.content.splitlines()
            start_idx = max(0, chunk.start_line - 1)
            for offset, text in enumerate(chunk_lines):
                target_idx = start_idx + offset
                if target_idx >= len(lines):
                    lines.extend([""] * (target_idx - len(lines) + 1))
                lines[target_idx] = text
        reconstructed[fp] = "\n".join(lines) + "\n"
    return reconstructed


def _join_route_path(prefix: str, path: str) -> str:
    clean_prefix = prefix.strip().rstrip("/")
    clean_path = path.strip()
    if not clean_path.startswith("/"):
        clean_path = "/" + clean_path
    if not clean_prefix:
        return clean_path
    if not clean_prefix.startswith("/"):
        clean_prefix = "/" + clean_prefix
    if clean_path == "/":
        return clean_prefix
    return f"{clean_prefix}{clean_path}"


def _module_candidates_for_file(file_path: str) -> list[str]:
    pure = PurePosixPath(file_path)
    parts = list(pure.parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    if not parts:
        return []
    if parts[-1] == "__init__.py":
        parts = parts[:-1]
    elif parts[-1].endswith(".py"):
        parts[-1] = parts[-1][:-3]
    if not parts:
        return []
    return [".".join(parts), parts[-1]]


def _resolve_router_mount_prefixes(file_contents: dict[str, str]) -> dict[str, str]:
    """Resolve effective FastAPI mount prefixes across `include_router(...)` calls."""
    module_to_file: dict[str, str] = {}
    local_prefix: dict[str, str] = {}
    for fp, content in file_contents.items():
        if not fp.endswith(".py"):
            continue
        for mod in _module_candidates_for_file(fp):
            module_to_file.setdefault(mod, fp)
        prefix_match = _ROUTER_PREFIX_RE.search(content)
        if prefix_match:
            local_prefix[fp] = prefix_match.group(1)

    parent_of: dict[str, tuple[str, str]] = {}
    for fp, content in file_contents.items():
        if not fp.endswith(".py"):
            continue
        imports: dict[str, str] = {}
        for imp_match in _FROM_IMPORT_RE.finditer(content):
            mod_name = imp_match.group(1).strip()
            names_raw = imp_match.group(2)
            for item in names_raw.split(","):
                item = item.strip()
                if not item:
                    continue
                if " as " in item:
                    orig, alias = [p.strip() for p in item.split(" as ", 1)]
                else:
                    orig, alias = item, item
                target_fp = module_to_file.get(f"{mod_name}.{orig}") or module_to_file.get(mod_name)
                if target_fp:
                    imports[alias] = target_fp

        for inc_match in _INCLUDE_ROUTER_RE.finditer(content):
            target_expr = inc_match.group(2).strip()
            kwargs_part = inc_match.group(3) or ""
            kw_prefix_match = _PREFIX_KWARG_RE.search(kwargs_part)
            mount_prefix = kw_prefix_match.group(1) if kw_prefix_match else ""
            base_ident = target_expr.split(".", 1)[0]
            child_fp = imports.get(base_ident)
            if child_fp and child_fp != fp:
                parent_of[child_fp] = (fp, mount_prefix)

    effective: dict[str, str] = {}
    for fp in file_contents:
        if not fp.endswith(".py"):
            continue
        chain: list[str] = []
        visited: set[str] = set()
        curr: str | None = fp
        while curr is not None and curr not in visited:
            visited.add(curr)
            if curr in local_prefix:
                chain.append(local_prefix[curr])
            parent_info = parent_of.get(curr)
            if parent_info is None:
                break
            parent_fp, mount_prefix = parent_info
            if mount_prefix:
                chain.append(mount_prefix)
            curr = parent_fp
        combined = ""
        for seg in reversed(chain):
            combined = _join_route_path(combined, seg) if combined else seg
        if combined:
            effective[fp] = combined
    return effective


def _extract_python_fields(content: str, class_end_pos: int) -> list[str]:
    fields: list[str] = []
    for line in content[class_end_pos:].splitlines()[:25]:
        if line and not line.startswith((" ", "\t")):
            break
        match = _PY_FIELD_RE.match(line)
        if match:
            fields.append(f"{match.group(1)}: {match.group(2).strip()}")
    return fields


def _discover_routes_in_file(
    file_path: str, content: str, *, mounted_prefix: str = ""
) -> list[DiscoveredRoute]:
    routes: list[DiscoveredRoute] = []
    lower = file_path.lower()
    if lower.endswith(".py"):
        prefix = mounted_prefix
        if not prefix:
            prefix_match = _ROUTER_PREFIX_RE.search(content)
            prefix = prefix_match.group(1) if prefix_match else ""
        for match in _PY_ROUTE_DECORATOR_RE.finditer(content):
            method = match.group(2).upper()
            path = match.group(3)
            kwargs_part = match.group(4) or ""
            resp_match = _RESPONSE_MODEL_RE.search(kwargs_part)
            response_model = resp_match.group(1) if resp_match else None
            after = content[match.end() : match.end() + 200]
            def_match = _PY_DEF_RE.search(after)
            handler_name = def_match.group(1) if def_match else "unknown_handler"
            start_line = content[: match.start()].count("\n") + 1
            routes.append(
                DiscoveredRoute(
                    method=method,
                    path=path,
                    full_path=_join_route_path(prefix, path),
                    handler_name=handler_name,
                    response_model=response_model,
                    file_path=file_path,
                    start_line=start_line,
                )
            )
    elif lower.endswith((".js", ".ts", ".jsx", ".tsx")):
        for match in _JS_ROUTE_RE.finditer(content):
            method = match.group(1).upper()
            path = match.group(2)
            start_line = content[: match.start()].count("\n") + 1
            routes.append(
                DiscoveredRoute(
                    method=method,
                    path=path,
                    full_path=path,
                    handler_name="route_handler",
                    response_model=None,
                    file_path=file_path,
                    start_line=start_line,
                )
            )
    return routes


def _discover_schemas_in_file(file_path: str, content: str) -> list[DiscoveredSchema]:
    schemas: list[DiscoveredSchema] = []
    lower = file_path.lower()
    if lower.endswith(".py"):
        for pattern, kind in (
            (_PY_SCHEMA_CLASS_RE, "pydantic_model"),
            (_PY_DATACLASS_RE, "dataclass"),
        ):
            for match in pattern.finditer(content):
                name = match.group(1)
                start_line = content[: match.start()].count("\n") + 1
                fields = _extract_python_fields(content, match.end())
                schemas.append(
                    DiscoveredSchema(
                        name=name,
                        kind=kind,
                        fields=fields,
                        file_path=file_path,
                        start_line=start_line,
                    )
                )
    elif lower.endswith((".ts", ".tsx")):
        for match in _TS_INTERFACE_RE.finditer(content):
            start_line = content[: match.start()].count("\n") + 1
            schemas.append(
                DiscoveredSchema(
                    name=match.group(1),
                    kind="ts_interface",
                    fields=[],
                    file_path=file_path,
                    start_line=start_line,
                )
            )
    return schemas


def _extract_doc_mentioned_routes(content: str) -> list[str]:
    mentioned: list[str] = []
    seen: set[str] = set()
    for pattern in (_DOC_METHOD_PATH_RE, _DOC_TABLE_ROUTE_RE):
        for match in pattern.finditer(content):
            sig = f"{match.group(1).upper()} {match.group(2)}"
            if sig not in seen:
                seen.add(sig)
                mentioned.append(sig)
    return mentioned


def discover_repository_docs(
    chunks: Sequence[Any],
    *,
    file_contents: dict[str, str] | None = None,
) -> DocumentationDiscoveryReport:
    """Discover API routes, schemas, symbol-test-doc links, and stale/missing docs."""
    reconstructed = reconstruct_files_from_chunks(chunks)
    if file_contents:
        reconstructed.update(file_contents)
    file_contents = reconstructed
    mount_prefixes = _resolve_router_mount_prefixes(file_contents)

    routes: list[DiscoveredRoute] = []
    schemas: list[DiscoveredSchema] = []
    doc_files: list[DocFileSummary] = []
    test_file_contents: dict[str, str] = {}
    doc_file_contents: dict[str, str] = {}

    for fp in sorted(file_contents):
        content = file_contents[fp]
        if is_doc_file(fp):
            doc_file_contents[fp] = content
            headings = [m.group(2).strip() for m in _MD_HEADING_RE.finditer(content)]
            mentioned = _extract_doc_mentioned_routes(content)
            doc_files.append(
                DocFileSummary(file_path=fp, headings=headings, mentioned_routes=mentioned)
            )
        elif is_test_file(fp):
            test_file_contents[fp] = content
        else:
            routes.extend(
                _discover_routes_in_file(fp, content, mounted_prefix=mount_prefixes.get(fp, ""))
            )
            schemas.extend(_discover_schemas_in_file(fp, content))

    symbol_links: list[SymbolLink] = []
    seen_symbols: set[tuple[str, str]] = set()
    for chunk in chunks:
        if is_doc_file(chunk.file_path) or is_test_file(chunk.file_path):
            continue
        sym_name = getattr(chunk, "symbol_name", "") or ""
        sym_type = getattr(chunk, "symbol_type", "") or ""
        if len(sym_name) < 3 or sym_type == "module":
            continue
        key = (sym_name, chunk.file_path)
        if key in seen_symbols:
            continue
        seen_symbols.add(key)
        pattern = re.compile(rf"\b{re.escape(sym_name)}\b")
        test_refs = [
            tf for tf, tcontent in sorted(test_file_contents.items()) if pattern.search(tcontent)
        ]
        doc_refs = [
            df for df, dcontent in sorted(doc_file_contents.items()) if pattern.search(dcontent)
        ]
        symbol_links.append(
            SymbolLink(
                symbol_name=sym_name,
                symbol_type=sym_type,
                file_path=chunk.file_path,
                start_line=chunk.start_line,
                test_refs=test_refs,
                doc_refs=doc_refs,
            )
        )

    combined_docs_text = "\n".join(doc_file_contents.values())
    known_route_signatures = {f"{r.method} {r.full_path}" for r in routes} | {
        f"{r.method} {r.path}" for r in routes
    }
    known_paths = {r.full_path for r in routes} | {r.path for r in routes}

    missing_routes: list[str] = []
    for route in routes:
        if route.full_path not in combined_docs_text and route.path not in combined_docs_text:
            sig = f"{route.method} {route.full_path}"
            if sig not in missing_routes:
                missing_routes.append(sig)

    stale_routes: list[str] = []
    for doc in doc_files:
        for mentioned in doc.mentioned_routes:
            _, path = mentioned.split(" ", 1)
            if mentioned not in known_route_signatures and path not in known_paths:
                if mentioned not in stale_routes:
                    stale_routes.append(mentioned)

    missing_schemas: list[str] = []
    for schema in schemas:
        if not re.search(rf"\b{re.escape(schema.name)}\b", combined_docs_text):
            if schema.name not in missing_schemas:
                missing_schemas.append(schema.name)

    missing_sections: list[str] = []
    has_readme = any(
        PurePosixPath(d.file_path).name.lower().startswith("readme") for d in doc_files
    )
    all_headings_lower = " ".join(h.lower() for d in doc_files for h in d.headings)
    if not has_readme:
        missing_sections.append("README.md")
    if routes and not any(k in all_headings_lower for k in ("api", "endpoint", "route")):
        missing_sections.append("API Endpoints")
    if test_file_contents and not any(k in all_headings_lower for k in ("test", "verification")):
        missing_sections.append("Testing")

    return DocumentationDiscoveryReport(
        routes=routes,
        schemas=schemas,
        symbol_links=symbol_links,
        existing_doc_files=doc_files,
        missing_routes=missing_routes,
        stale_routes=stale_routes,
        missing_schemas=missing_schemas,
        missing_sections=missing_sections,
    )
