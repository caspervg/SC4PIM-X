import errno
import os
import struct
import time

import pytest

from sc4pimx.S3DTexturesHolder import S3DTexturesHolder
from sc4pimx.SC4DatTools import SC4Entry


class Canvas:
    def __init__(self):
        self.current = 0

    def SetCurrent(self):
        self.current += 1

    def Refresh(self, erase):
        pass


def broken_entry(tmp_path, name="bad.fsh"):
    """An entry whose bytes are no FSH texture."""
    content = b"no texture here"
    path = tmp_path / name
    path.write_bytes(content)
    return SC4Entry(struct.pack("IIIII", 0x7AB50E44, 1, 2, 0, len(content)), 0, str(path))


def unreadable_entry(tmp_path, name="slow.fsh"):
    """An entry backed by a named pipe: reading it cannot finish before release() is called."""
    if not hasattr(os, "mkfifo"):
        pytest.skip("named pipes are needed to hold a texture read back")
    path = tmp_path / name
    os.mkfifo(path)
    return SC4Entry(struct.pack("IIIII", 0x7AB50E44, 1, 2, 0, 16), 0, str(path))


def release(entry):
    """Open the pipe for writing and close it at once, which lets its reader finish."""
    deadline = time.monotonic() + 5
    while True:
        try:
            os.close(os.open(entry.fileName, os.O_WRONLY | os.O_NONBLOCK))
            return
        except OSError as error:
            # ENXIO: nothing has opened the pipe for reading yet
            if error.errno != errno.ENXIO or time.monotonic() > deadline:
                raise
            time.sleep(0.005)


def test_new_holder_is_an_empty_day_cache():
    canvas = Canvas()

    holder = S3DTexturesHolder(canvas)

    assert holder.textures == {}
    assert holder.glCanvas == canvas
    assert holder.night_mode is False
    assert holder.current_night is False
    assert holder.mipmaps is True
    assert holder.notify_on_decode is True
    assert holder.max_texture_bytes == 256 * 1024 * 1024
    assert canvas.current == 0


def test_two_holders_do_not_share_textures():
    first = S3DTexturesHolder(Canvas())
    second = S3DTexturesHolder(Canvas())

    first.PrecacheTex((1, 2), None)

    assert list(first.textures) == [(1, 2)]
    assert second.textures == {}


def test_night_mode_reports_only_real_changes():
    canvas = Canvas()
    holder = S3DTexturesHolder(canvas)

    assert holder.SetNightMode(False) is False
    assert canvas.current == 0
    assert holder.SetNightMode("yes") is True
    assert holder.night_mode is True
    assert holder.SetNightMode(1) is False
    assert canvas.current == 1
    assert holder.SetNightMode(0) is True
    assert holder.night_mode is False
    assert canvas.current == 2


def test_binding_an_unknown_texture_fails():
    holder = S3DTexturesHolder(Canvas())

    assert holder.SetCurrentTex((1, 2)) is False


def test_binding_a_texture_registered_without_any_entry_fails():
    holder = S3DTexturesHolder(Canvas())
    holder.PrecacheTex((1, 2), None)

    assert holder.SetCurrentTex((1, 2), layer=3) is False


def test_undecodable_texture_is_cached_but_never_bound(tmp_path):
    canvas = Canvas()
    holder = S3DTexturesHolder(canvas)
    entry = broken_entry(tmp_path)
    holder.PrecacheTex((1, 2), entry)

    assert holder.flush_pending() is True
    assert holder.SetCurrentTex((1, 2)) is False
    holder.PrecacheTex((1, 2), entry)
    assert holder.flush_pending() is True
    assert holder.SetCurrentTex((1, 2), layer=-1) is False
    assert list(holder.textures) == [(1, 2)]


def test_flush_with_no_time_left_reports_not_ready_until_flushed_again(tmp_path):
    holder = S3DTexturesHolder(Canvas())
    entry = unreadable_entry(tmp_path)
    holder.PrecacheTex((1, 2), entry)

    try:
        assert holder.flush_pending(timeout=0) is False
    finally:
        release(entry)
    assert holder.flush_pending() is True
    assert holder.flush_pending(timeout=0) is True


def test_flush_waits_only_for_the_keys_it_is_given(tmp_path):
    holder = S3DTexturesHolder(Canvas())
    entry = unreadable_entry(tmp_path)
    holder.PrecacheTex((1, 2), entry)

    try:
        assert holder.flush_pending(timeout=0, keys=[(9, 9)]) is True
        assert holder.flush_pending(timeout=0, keys=[]) is True
        assert holder.flush_pending(timeout=0, keys=[(1, 2)]) is False
    finally:
        release(entry)


def test_flush_of_an_empty_cache_is_ready():
    canvas = Canvas()
    holder = S3DTexturesHolder(canvas)

    assert holder.flush_pending() is True
    assert canvas.current == 1


def test_night_toggle_with_a_night_sibling_can_be_flushed(tmp_path):
    holder = S3DTexturesHolder(Canvas())
    night = unreadable_entry(tmp_path, "night.fsh")
    holder.PrecacheTex((1, 2), broken_entry(tmp_path), night)
    # the night sibling is not read while the holder is in day mode
    assert holder.flush_pending() is True

    holder.SetNightMode(True)

    try:
        assert holder.flush_pending(timeout=0) is False
    finally:
        release(night)
    assert holder.flush_pending() is True
    assert holder.SetCurrentTex((1, 2)) is False
    assert holder.current_night is False


def test_night_toggle_without_a_night_sibling_needs_no_new_decode(tmp_path):
    holder = S3DTexturesHolder(Canvas())
    holder.PrecacheTex((1, 2), broken_entry(tmp_path))
    assert holder.flush_pending() is True

    holder.SetNightMode(True)

    assert holder.flush_pending(timeout=0) is True


def test_release_keys_drops_only_the_named_textures():
    canvas = Canvas()
    holder = S3DTexturesHolder(canvas)
    for key in [(1, 1), (2, 2), (3, 3)]:
        holder.PrecacheTex(key, None)

    holder.release_keys([])
    holder.release_keys([(2, 2), (9, 9)])
    holder.release_keys([(2, 2)])

    assert sorted(holder.textures) == [(1, 1), (3, 3)]
    # nothing was uploaded, so the GL context is never needed
    assert canvas.current == 0


def test_free_empties_the_cache_and_the_holder_stays_usable(tmp_path):
    canvas = Canvas()
    holder = S3DTexturesHolder(canvas)
    holder.PrecacheTex((1, 2), broken_entry(tmp_path))

    holder.Free()
    holder.Free()

    assert holder.textures == {}
    assert canvas.current == 2
    assert holder.SetCurrentTex((1, 2)) is False
    holder.PrecacheTex((1, 2), None)
    assert list(holder.textures) == [(1, 2)]
