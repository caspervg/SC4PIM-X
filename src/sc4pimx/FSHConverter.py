"""decodeFSH: (layer count, true alpha, RGB bytes, alpha bytes, (width, height)), layers concatenated."""
from __future__ import annotations

from typing import Tuple

import numpy as np

from .FSHReader import FSHReader

try:
    import sc4pimx_qfs as _native
except ImportError:
    _native = None
FSH_BACKEND = "python" if _native is None else "rust"


def _decode_python(buffer):
    entries = FSHReader.parse(buffer).entries
    if not entries:
        raise ValueError("FSH file contains no entries")
    size = None
    layers = []
    for entry in entries:
        if not entry.bitmaps:
            continue
        top = entry.bitmaps[0]  # the rest are mipmaps
        if size not in (None, (top.width, top.height)):
            break
        size = top.width, top.height
        layers.append(FSHReader.convert_to_rgba8(top))
    if not layers:
        raise ValueError("FSH entry contains no bitmaps")
    rgba = np.frombuffer(b"".join(layers), np.uint8).reshape(-1, 4)
    alpha = rgba[:, 3]
    return len(layers), bool((alpha < 255).any()), rgba[:, :3].tobytes(), alpha.tobytes(), size


def decodeFSH(buffer: bytes) -> Tuple[int, bool, bytes, bytes, Tuple[int, int]]:
    return _decode_python(buffer) if _native is None else _native.decode_fsh(bytes(buffer))
