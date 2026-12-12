"""Public source adapters, exported lazily to avoid unrelated import side effects.

The package-level adapter names remain backwards compatible. Importing this
package alone does not import ANA, COES SICOES, or SENAMHI implementations.
"""
from __future__ import annotations

from importlib import import_module
from typing import Any

__all__ = ["ANAExportAdapter", "COESSICOESSource", "SENAMHIExportAdapter"]

_EXPORTS = {
    "ANAExportAdapter": (".ana", "ANAExportAdapter"),
    "COESSICOESSource": (".coes_sicoes", "COESSICOESSource"),
    "SENAMHIExportAdapter": (".senamhi", "SENAMHIExportAdapter"),
}


def __getattr__(name: str) -> Any:
    """Resolve public adapter exports only when a caller requests them."""
    try:
        module_name, attribute_name = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from exc
    module = import_module(module_name, package=__name__)
    value = getattr(module, attribute_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
