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


def _loader(monkeypatch, later):
    monkeypatch.setattr(SC4Data.wx, "CallLater", lambda ms, fn: later.append(fn))
    loader = ImageListLoaderTexture(SimpleNamespace())
    loader.keepGoing = True
    loader._FinalizeTextureLists = lambda: None
    done = []
    loader.on_done = lambda: done.append(True)
    return loader, done


def test_drain_stops_after_stop(monkeypatch):
    later = []
    loader, done = _loader(monkeypatch, later)
    added = []
    loader._AddTextureImage = lambda *item: added.append(item)
    loader._pending.extend([("a",), ("b",)])

    loader.Stop()
    loader._Drain()

    assert added == [] and later == [] and done == [True]


def test_a_texture_that_fails_does_not_stop_the_drain(monkeypatch, caplog):
    later = []
    loader, done = _loader(monkeypatch, later)
    entry = SimpleNamespace(tgi=(0x7AB50E44, 0x0986135E, 0x1234), fileName="bad.dat")
    added = []

    def add(rgb, size, alpha, tex_entry, layers):
        if tex_entry is entry:
            raise ValueError("bad image")
        added.append(tex_entry)

    loader._AddTextureImage = add
    good = SimpleNamespace(tgi=(0x7AB50E44, 0x0986135E, 0x5678), fileName="good.dat")
    loader._pending.extend([(b"", (64, 64), False, entry, 1), (b"", (64, 64), False, good, 1)])
    loader._decoded_all = True

    loader._Drain()

    assert added == [good] and done == [True] and loader.done
    assert "bad.dat" in caplog.text
