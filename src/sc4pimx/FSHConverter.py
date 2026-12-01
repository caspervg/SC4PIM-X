"""FSH Converter for SC4PIM.

This module provides FSH texture file decoding functionality.
Pure Python implementation replacing the original FSHConverter.pyd binary extension.
"""

from typing import Tuple

import numpy as np

from .FSHReader import FSHReader

try:
    import sc4pimx_qfs as _native_fsh
    FSH_BACKEND = "rust"
except ImportError:
    _native_fsh = None
    FSH_BACKEND = "python"


def _decode_fsh_python(buffer: bytes) -> Tuple[int, bool, bytes, bytes, Tuple[int, int]]:
    record = FSHReader.parse(buffer)

    if not record.entries:
        raise ValueError("FSH file contains no entries")

    width = height = None
    layers = []
    for entry in record.entries:
        if not entry.bitmaps:
            continue
        # The first bitmap is the highest-resolution image; the rest are mipmaps.
        bitmap = entry.bitmaps[0]
        if width is None:
            width, height = bitmap.width, bitmap.height
        elif (bitmap.width, bitmap.height) != (width, height):
            # Layers must share dimensions to be concatenated; stop here.
            break
        layers.append(FSHReader.convert_to_rgba8(bitmap))

    if not layers:
        raise ValueError("FSH entry contains no bitmaps")

    # Split each layer into RGB and Alpha, concatenated layer after layer.
    stacked = np.concatenate(
        [np.frombuffer(layer, dtype=np.uint8).reshape(-1, 4) for layer in layers],
        axis=0,
    )
    img_data = np.ascontiguousarray(stacked[:, :3]).tobytes()
    alpha_arr = stacked[:, 3]
    alpha_data = alpha_arr.tobytes()
    true_alpha = bool(np.any(alpha_arr < 255))

    return (
        len(layers),          # Number of equal-sized texture layers
        true_alpha,           # Has meaningful alpha channel
        img_data,             # RGB image data (all layers concatenated)
        alpha_data,           # Alpha data (all layers concatenated)
        (width, height),      # Size
    )


def decodeFSH(buffer: bytes) -> Tuple[int, bool, bytes, bytes, Tuple[int, int]]:
    """Decode an FSH texture file.

    This function maintains API compatibility with the original FSHConverter.pyd module.
    """
    if _native_fsh is not None:
        return _native_fsh.decode_fsh(bytes(buffer))
    return _decode_fsh_python(buffer)
