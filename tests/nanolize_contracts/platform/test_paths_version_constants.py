import pytest

from sc4pimx import (
    LotTextures,
    NetworkTileResolver,
    SC4Constants,
    SC4Data,
    SC4DatTools,
    SC4MenuScanner,
    SC4NetworkRules,
    SC4PIMApp,
    SC4T21Data,
    paths,
    version,
)


@pytest.fixture
def data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path / "sc4pimx"


def test_user_data_locations_follow_appdata(data_dir):
    assert paths.user_data_path("a.txt") == data_dir / "a.txt"
    assert paths.catalog_db_path() == data_dir / "Catalog.db"
    assert paths.image_db_dir() == data_dir / "ImageDB"
    assert paths.image_db_dir(True) == data_dir / "ImageDBLarge"
    assert paths.image_db_path("x.jpg") == data_dir / "ImageDB" / "x.jpg"
    assert paths.image_db_path("x.jpg", large=True) == data_dir / "ImageDBLarge" / "x.jpg"
    assert paths.sc4path_thumb_dir() == data_dir / "ImageDBPaths"
    assert not data_dir.exists()

    assert paths.ensure_user_data_dir() == data_dir
    assert data_dir.is_dir()
    assert paths.ensure_user_data_dir() == data_dir


@pytest.mark.parametrize("appdata", [None, ""])
def test_without_appdata_user_data_is_under_the_home_directory(monkeypatch, tmp_path, appdata):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    if appdata is None:
        monkeypatch.delenv("APPDATA", raising=False)
    else:
        monkeypatch.setenv("APPDATA", appdata)

    assert paths.user_data_path("a.txt") == tmp_path / ".local" / "share" / "sc4pimx" / "a.txt"


@pytest.mark.parametrize(
    "iid, size, name",
    [
        (0, None, "0x00000000-192x128.png"),
        (0x1234ABCD, None, "0x1234ABCD-192x128.png"),
        (0xFFFFFFFF, (1, 2), "0xFFFFFFFF-1x2.png"),
        (-1, None, "0xFFFFFFFF-192x128.png"),
        (0x100000001, (64, 64), "0x00000001-64x64.png"),
    ],
)
def test_path_thumbnail_name_holds_the_iid_and_size(data_dir, iid, size, name):
    assert paths.SC4PATH_THUMB_SIZE == (192, 128)
    result = paths.sc4path_thumb_path(iid) if size is None else paths.sc4path_thumb_path(iid, size)

    assert result == data_dir / "ImageDBPaths" / name


def test_a_user_file_overrides_the_bundled_one_while_it_exists(data_dir):
    bundled = paths.asset_path("new_properties.xml")
    assert bundled.parts[-2:] == ("assets", "new_properties.xml")
    assert bundled.is_file()
    assert paths.data_file_path("new_properties.xml") == bundled
    assert paths.is_user_override("new_properties.xml") is False
    assert paths.override_label("new_properties.xml") == ""

    data_dir.mkdir()
    user = data_dir / "new_properties.xml"
    user.write_text('<Root DisplayName="  My Set  "/>', encoding="utf-8")
    assert paths.data_file_path("new_properties.xml") == user
    assert paths.is_user_override("new_properties.xml") is True
    assert paths.override_label("new_properties.xml") == "My Set"

    for unusable in ("<Root/>", '<Root DisplayName=""/>', "<Root", ""):
        user.write_text(unusable, encoding="utf-8")
        assert paths.override_label("new_properties.xml") == ""

    user.unlink()
    assert paths.data_file_path("new_properties.xml") == bundled
    assert paths.is_user_override("new_properties.xml") is False


def test_a_user_background_takes_precedence(data_dir):
    bundled = paths.asset_path("backgrounds", "none.png")
    assert bundled.parts[-3:] == ("assets", "backgrounds", "none.png")
    assert paths.background_path("none.png") == bundled

    user = data_dir / "backgrounds" / "none.png"
    user.parent.mkdir(parents=True)
    user.write_bytes(b"x")
    assert paths.background_path("none.png") == user


def test_asset_path_joins_parts_below_the_assets_folder():
    root = paths.asset_path()

    assert root.name == "assets"
    assert paths.asset_path("lang", "en.toml") == root / "lang" / "en.toml"


@pytest.mark.parametrize(
    "override, expected",
    [(None, "2026.10.0"), ("", "2026.10.0"), ("v1.2.3", "1.2.3"), ("1.2.3", "1.2.3"), ("vv2", "v2"), ("dev-v", "dev-v")],
)
def test_version_can_be_overridden_by_the_environment(monkeypatch, override, expected):
    if override is None:
        monkeypatch.delenv("SC4PIMX_VERSION", raising=False)
    else:
        monkeypatch.setenv("SC4PIMX_VERSION", override)

    assert version.get_version() == expected


def test_shared_type_group_and_property_ids():
    c = SC4Constants
    assert (c.EXEMPLAR_TYPE, c.S3D_TYPE, c.FSH_TYPE, c.LTEXT_TYPE) == (0x6534284A, 0x5AD0E817, 0x7AB50E44, 0x2026960B)
    assert (c.NETWORK_FSH_GROUP, c.NETWORK_S3D_GROUP, c.T21_GROUP_ID) == (0x1ABE787D, 0xBADB57F1, 0x89AC5643)
    assert (c.PROP_EXEMPLAR_TYPE, c.PROP_EXEMPLAR_NAME, c.PROP_EXEMPLAR_ID) == (0x10, 0x20, 0x21)
    assert (c.RKT0, c.RKT1, c.RKT2) == (0x27812820, 0x27812821, 0x27812822)
    assert (c.RKT3, c.RKT4, c.RKT5) == (0x27812823, 0x27812824, 0x27812825)
    assert c.RKT4XM == 0x27812924
    assert c.T21_EXEMPLAR_KIND == 0x21
    assert c.T21_CATEGORY_ID == 0x7A21C001
    # The modules that used to define these values still offer them.
    assert LotTextures.LOT_TEXTURE_TYPE == 0x7AB50E44
    assert NetworkTileResolver.FSH_TYPE == 0x7AB50E44
    assert NetworkTileResolver.S3D_TYPE == 0x5AD0E817
    assert NetworkTileResolver.NETWORK_FSH_GROUP == 0x1ABE787D
    assert NetworkTileResolver.NETWORK_S3D_GROUP == 0xBADB57F1
    assert SC4Data.S3D_TYPE == 0x5AD0E817
    assert SC4DatTools.T21_EXEMPLAR_KIND == 0x21
    assert SC4MenuScanner.BUILDING_EXEMPLAR_TYPE == 0x6534284A
    assert SC4MenuScanner.PROP_EXEMPLAR_NAME == 0x20
    assert SC4NetworkRules.LTEXT_TYPE == 0x2026960B
    assert SC4PIMApp.T21_CATEGORY_ID == 0x7A21C001
    assert SC4T21Data.EXEMPLAR_TYPE_ID == 0x6534284A
    assert (SC4T21Data.PROP_EXEMPLAR_TYPE, SC4T21Data.PROP_EXEMPLAR_NAME, SC4T21Data.PROP_EXEMPLAR_ID) == (0x10, 0x20, 0x21)
    assert SC4T21Data.T21_CATEGORY_ID == 0x7A21C001
    assert SC4T21Data.T21_GROUP_ID == 0x89AC5643
