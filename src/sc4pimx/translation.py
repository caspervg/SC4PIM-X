"""`from .translation import *` yields the message keys of assets/lang/en.toml overlaid with the selected language."""
from __future__ import annotations

import logging
import tomllib

from .config import load_settings
from .paths import asset_path, user_data_path

DEFAULT_LANGUAGE = "en"
logger = logging.getLogger(__name__)
__all__: list[str] = []


def available_languages() -> list[str]:
    folder = asset_path("lang")
    return sorted(p.stem for p in folder.glob("*.toml")) if folder.is_dir() else [DEFAULT_LANGUAGE]


def _load_language(code: str) -> dict:
    # A broken user override must not hide the bundled file, nor abort startup.
    for path in (user_data_path(f"lang/{code}.toml"), asset_path("lang", f"{code}.toml")):
        if path.exists():
            try:
                with open(path, "rb") as stream:
                    return tomllib.load(stream)
            except (OSError, tomllib.TOMLDecodeError) as exc:
                logger.error("Could not load language file %s: %s", path, exc)
    return {}


def language_display_name(code: str) -> str:
    meta = _load_language(code).get("meta", {})
    name = meta.get("Name") if isinstance(meta, dict) else None
    return name.strip() if isinstance(name, str) and name.strip() else code


def _export(key: str) -> None:
    if key not in __all__:
        __all__.append(key)


def _apply(data: dict) -> None:
    for section in ("strings", "lists"):
        for key, value in data.get(section, {}).items():
            globals()[key] = value
            _export(key)
    categories = data.get("categories")
    if not isinstance(categories, dict):
        return
    localized = globals().setdefault("categoryLocalized", {})
    for key, value in categories.items():
        try:
            category = int(str(key), 16)
        except (TypeError, ValueError):
            logger.error("Ignoring invalid translated category ID %r", key)
            continue
        if isinstance(value, str):
            localized[category] = value
        else:
            logger.error("Ignoring non-text translation for category 0x%08X", category)
    _export("categoryLocalized")


_apply(_load_language(DEFAULT_LANGUAGE))
_selected = str(load_settings().get("Language", DEFAULT_LANGUAGE))
if _selected and _selected != DEFAULT_LANGUAGE:
    _apply(_load_language(_selected))
