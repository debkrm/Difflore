"""Tree-sitter parser registry for supported Milestone 2 languages."""

from __future__ import annotations

import logging
from functools import lru_cache
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as pkg_version

from tree_sitter import Language, Parser

logger = logging.getLogger(__name__)


@lru_cache(maxsize=8)
def get_language(language_name: str) -> Language | None:
    """Return compiled Tree-sitter Language for supported languages, or None."""
    try:
        if language_name == "python":
            import tree_sitter_python

            return Language(tree_sitter_python.language())
        if language_name == "javascript":
            import tree_sitter_javascript

            return Language(tree_sitter_javascript.language())
        if language_name == "typescript":
            import tree_sitter_typescript

            return Language(tree_sitter_typescript.language_typescript())
        if language_name == "tsx":
            import tree_sitter_typescript

            return Language(tree_sitter_typescript.language_tsx())
        if language_name == "json":
            import tree_sitter_json

            return Language(tree_sitter_json.language())
        if language_name == "yaml":
            import tree_sitter_yaml

            return Language(tree_sitter_yaml.language())
        if language_name == "markdown":
            import tree_sitter_markdown

            return Language(tree_sitter_markdown.language())
    except Exception as exc:
        logger.warning(
            "Tree-sitter language unavailable, falling back to text chunker",
            extra={"language": language_name, "error": str(exc)},
        )
        return None
    return None


def create_parser(language_name: str) -> Parser | None:
    """Create a Tree-sitter Parser configured for language_name, or None if unsupported."""
    lang = get_language(language_name)
    if lang is None:
        return None
    return Parser(lang)


def get_parser_version() -> str:
    """Return the installed Tree-sitter parser version string."""
    try:
        return f"tree-sitter-{pkg_version('tree-sitter')}"
    except PackageNotFoundError:
        return "tree-sitter-unknown"
