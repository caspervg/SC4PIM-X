from types import SimpleNamespace

from sc4pimx import SC4Data
from sc4pimx.SC4Data import ImageListLoaderTexture


def test_drain_adds_textures_in_slices_and_finalizes_once(monkeypatch):
    later = []
    monkeypatch.setattr(SC4Data.wx, "CallLater", lambda ms, fn: later.append(fn))
    loader = ImageListLoaderTexture(SimpleNamespace())
    loader.keepGoing = True
    added, finalized = [], []
    loader._AddTextureImage = lambda *item: added.append(item)
    loader._FinalizeTextureLists = lambda: finalized.append(True)
    progress, done = [], []
    loader.on_progress = lambda a, t: progress.append((a, t))
    loader.on_done = lambda: done.append(loader.done)
    loader.total = 2
    loader.DRAIN_SLICE_SECONDS = 0  # one slice adds nothing, so every call reschedules

    loader._pending.extend([("a",), ("b",)])
    loader._Drain()
    assert added == [] and len(later) == 1 and progress == [(0, 2)]

    loader.DRAIN_SLICE_SECONDS = 1
    loader._Drain()
    assert added == [("a",), ("b",)] and len(later) == 2 and not finalized  # the worker is still decoding
    assert progress[-1] == (2, 2) and not done

    loader._decoded_all = True
    loader._Drain()
    assert finalized == [True] and len(later) == 2 and done == [True]
