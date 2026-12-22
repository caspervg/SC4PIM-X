import contextlib
import struct

from PIL import Image

from sc4pimx import SC4PathPicker
from sc4pimx.SC4DatTools import SC4Entry
from sc4pimx.SC4PathReader import SC4PATH_MODEL_GID, SC4PATH_TYPE, SC4PathCatalogItem

CAR = (115, 215, 115)
CAR_BELOW_GRADE = (71, 133, 71)
TRAIN = (235, 115, 115)
BACKGROUND = (30, 36, 42)


def path_text(transport=1, entry_side=0, height=0):
    lines = ["SC4PATHS", "1.2", "1", "0", "0", str(transport), "0", str(entry_side), "2", "0",
             "2", "-8,0,%d" % height, "8,0,%d" % height]
    return "\r\n".join(lines) + "\r\n"


def catalog_item(tmp_path, text, iid=0x1234):
    data = text.encode("latin-1")
    source = tmp_path / ("entry-%x.dat" % iid)
    source.write_bytes(data)
    header = struct.pack("IIIII", SC4PATH_TYPE, SC4PATH_MODEL_GID, iid, 0, len(data))
    entry = SC4Entry(header, 0, str(source))
    return SC4PathCatalogItem(iid=iid, gid=SC4PATH_MODEL_GID, file_name="paths.dat", entry=entry), source


def pixels_near(image, colour):
    data = image.tobytes()
    return sum(
        1 for i in range(0, len(data), 3)
        if all(abs(data[i + c] - colour[c]) <= 15 for c in range(3)))


def test_metadata_is_parsed_without_rendering_a_thumbnail(tmp_path):
    item, _ = catalog_item(tmp_path, path_text())

    metadata, image = SC4PathPicker.populate_sc4path_cache_worker(item)

    assert image is None
    assert metadata == {
        "transports": {1}, "paths": 1, "stops": 0, "warnings": 0,
        "warning_text": "", "file_name": "paths.dat", "error": ""}
    assert [p.name for p in tmp_path.iterdir()] == ["entry-1234.dat"]


def test_parser_warnings_are_counted_and_joined(tmp_path):
    item, _ = catalog_item(tmp_path, path_text(entry_side=1))

    metadata, _ = SC4PathPicker.populate_sc4path_cache_worker(item)

    assert metadata["warnings"] == 1
    assert metadata["warning_text"] == "Line 12: Entry point does not touch y = +8 edge"


def test_thumbnail_is_saved_as_png_in_the_transport_colour(tmp_path):
    item, _ = catalog_item(tmp_path, path_text())
    target = tmp_path / "thumb.png"

    _, image = SC4PathPicker.populate_sc4path_cache_worker(item, str(target))

    assert image.size == (192, 128)
    assert image.mode == "RGB"
    assert image.getpixel((0, 0)) == BACKGROUND
    assert pixels_near(image, CAR) > 20
    assert pixels_near(image, TRAIN) == 0
    with Image.open(target) as saved:
        assert saved.format == "PNG"
        assert saved.convert("RGB").tobytes() == image.tobytes()


def test_thumbnail_colour_follows_transport_and_depth(tmp_path):
    train, _ = catalog_item(tmp_path, path_text(transport=3), iid=1)
    tunnel, _ = catalog_item(tmp_path, path_text(height=-10), iid=2)

    _, train_image = SC4PathPicker.populate_sc4path_cache_worker(train, str(tmp_path / "a.png"))
    _, tunnel_image = SC4PathPicker.populate_sc4path_cache_worker(tunnel, str(tmp_path / "b.png"))

    assert pixels_near(train_image, TRAIN) > 20
    assert pixels_near(train_image, CAR) == 0
    assert pixels_near(tunnel_image, CAR_BELOW_GRADE) > 20
    assert pixels_near(tunnel_image, CAR) == 0


def test_unwritable_thumbnail_path_still_returns_metadata(tmp_path):
    item, _ = catalog_item(tmp_path, path_text())
    target = tmp_path / "no_such_directory" / "thumb.png"

    metadata, image = SC4PathPicker.populate_sc4path_cache_worker(item, str(target))

    assert image is None
    assert metadata["paths"] == 1
    assert not target.exists()


def test_a_parsed_item_is_not_read_again(tmp_path):
    item, source = catalog_item(tmp_path, path_text())
    first, _ = SC4PathPicker.populate_sc4path_cache_worker(item)
    source.unlink()

    second, image = SC4PathPicker.populate_sc4path_cache_worker(item, str(tmp_path / "later.png"))

    assert second == first
    assert image.size == (192, 128)


def test_unparsable_entry_reports_the_error_and_writes_nothing(tmp_path):
    item, source = catalog_item(tmp_path, "nonsense\r\n")
    target = tmp_path / "thumb.png"

    first, image = SC4PathPicker.populate_sc4path_cache_worker(item, str(target))
    source.write_bytes(path_text().encode("latin-1"))
    second, _ = SC4PathPicker.populate_sc4path_cache_worker(item, str(target))

    assert image is None
    assert first == {
        "transports": set(), "paths": 0, "stops": 0, "warnings": 0, "warning_text": "",
        "file_name": "paths.dat", "error": "parse error: Line 1: expected SC4PATHS header"}
    assert second == first
    assert not target.exists()


def test_item_without_an_entry_is_reported_missing(tmp_path):
    item = SC4PathCatalogItem(iid=1, gid=SC4PATH_MODEL_GID)

    metadata, image = SC4PathPicker.populate_sc4path_cache_worker(item, str(tmp_path / "thumb.png"))

    assert image is None
    assert metadata["error"] == "missing"
    assert metadata["file_name"] == ""
    assert list(tmp_path.iterdir()) == []


class Surface:
    def __init__(self):
        self.shown = []

    def ShowBitmapPreview(self, item, bitmap):
        self.shown.append((item, bitmap))


def test_builder_forwards_previews_only_when_complete_and_requested():
    surface = Surface()
    builder = SC4PathPicker.SC4PathImageBuilder(surface)
    item = SC4PathCatalogItem(iid=1, gid=0)

    assert builder.Show() is False
    assert builder.Show(item) is False
    assert builder.Show(bitmap="bitmap") is False
    assert builder.Show(item, "bitmap", show=False) is False
    assert surface.shown == []

    assert builder.Show(item, "first") is True
    assert builder.Show(item, "second") is True
    assert surface.shown == [(item, "first"), (item, "second")]


def test_destroyed_builder_no_longer_reaches_its_target():
    surface = Surface()
    builder = SC4PathPicker.SC4PathImageBuilder(surface)

    builder.Destroy()
    builder.Destroy()
    with contextlib.suppress(Exception):
        builder.Show(SC4PathCatalogItem(iid=1, gid=0), "bitmap")

    assert surface.shown == []
