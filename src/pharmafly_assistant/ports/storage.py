"""Storage ports: the catalog the matcher reads and the audit trail the use case writes."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, ContextManager, List, Protocol

from ..models import CatalogItem


class CatalogReader(Protocol):
    def all_items(self) -> List[CatalogItem]:
        """Every active catalog item, for matching."""


# opens the catalog file at a path; used as `with open_catalog(path) as store:`
CatalogOpener = Callable[[Path], ContextManager[CatalogReader]]


class AuditSink(Protocol):
    def write(self, event: str, **fields: Any) -> None:
        """Append one event to the audit trail."""
