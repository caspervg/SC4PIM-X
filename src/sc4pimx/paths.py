import os
import sys
from pathlib import Path

APP_DIR_NAME = "sc4pimx"
SC4PATH_THUMB_SIZE = (192, 128)


def project_root() -> Path:
    if getattr(sys, "frozen", False):  # PyInstaller bundle
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parents[2]


def asset_path(*parts: str) -> Path:
    return project_root().joinpath("assets", *parts)


def user_data_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    return (Path(appdata) if appdata else Path.home() / ".local" / "share") / APP_DIR_NAME


def user_data_path(name: str) -> Path:
    return user_data_dir() / name


def ensure_user_data_dir() -> Path:
    path = user_data_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path


def data_file_path(name: str) -> Path:
    """The per-user override of a bundled data file if present, else the one in assets/."""
    path = user_data_path(name)
    return path if path.exists() else asset_path(name)


def is_user_override(name: str) -> bool:
    return user_data_path(name).exists()


def override_label(name: str) -> str:
    """Root DisplayName attribute of the user's XML override, "" when unavailable."""
    path = user_data_path(name)
    if not path.exists():
        return ""
    try:
        import xml.etree.ElementTree as ET

        return (ET.parse(path).getroot().get("DisplayName") or "").strip()
    except Exception:
        return ""


def background_path(name: str) -> Path:
    path = user_data_dir() / "backgrounds" / name
    return path if path.exists() else asset_path("backgrounds", name)


def image_db_dir(large: bool = False) -> Path:
    return user_data_dir() / ("ImageDBLarge" if large else "ImageDB")


def image_db_path(name: str, large: bool = False) -> Path:
    return image_db_dir(large) / name


def catalog_db_path() -> Path:
    return user_data_dir() / "Catalog.db"


def sc4path_thumb_dir() -> Path:
    return user_data_dir() / "ImageDBPaths"


def sc4path_thumb_path(iid: int, size: tuple[int, int] = SC4PATH_THUMB_SIZE) -> Path:
    return sc4path_thumb_dir() / ("0x%08X-%dx%d.png" % (int(iid) & 0xFFFFFFFF, *size))
