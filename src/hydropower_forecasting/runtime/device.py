"""Optional PyTorch device selection with a deterministic CPU fallback."""

from __future__ import annotations

import logging

LOGGER = logging.getLogger(__name__)


def resolve_device(requested: str = "auto") -> str:
    """Resolve 'auto', 'cpu', or 'cuda' without making PyTorch mandatory."""
    if requested not in {"auto", "cpu", "cuda"}:
        raise ValueError("device must be one of: auto, cpu, cuda")
    if requested == "cpu":
        return "cpu"
    try:
        import torch
    except ImportError:
        if requested == "cuda":
            raise RuntimeError("CUDA was requested but optional dependency torch is not installed.")
        LOGGER.info("PyTorch is not installed; using CPU.")
        return "cpu"
    available = bool(torch.cuda.is_available())
    if requested == "cuda" and not available:
        raise RuntimeError("CUDA was requested but torch.cuda.is_available() is false.")
    return "cuda" if available and requested == "auto" or requested == "cuda" else "cpu"
