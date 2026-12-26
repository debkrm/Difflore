"""Grounded documentation discovery, validation, and /docs proposal service (M7)."""

from difflore.docs.discovery import (
    DiscoveredRoute,
    DiscoveredSchema,
    DocFileSummary,
    DocumentationDiscoveryReport,
    SymbolLink,
    discover_repository_docs,
)
from difflore.docs.validator import DocsValidationResult, validate_docs_diff

__all__ = [
    "DiscoveredRoute",
    "DiscoveredSchema",
    "DocFileSummary",
    "DocumentationDiscoveryReport",
    "DocsValidationResult",
    "SymbolLink",
    "discover_repository_docs",
    "validate_docs_diff",
]
