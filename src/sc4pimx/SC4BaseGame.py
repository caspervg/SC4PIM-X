"""The archives of the SimCity 4 install. The app reads them, but never writes them."""

import os

# The archives that the app loads from the install folder, in the load order of the game.
MAXIS_LOAD_ARCHIVES = (
    "simcity_1.dat",
    "simcity_2.dat",
    "simcity_3.dat",
    "simcity_4.dat",
    "simcity_5.dat",
    "ep1.dat",
    "sound.dat",
)
# The game keeps this archive in a language folder of the install, for example English\SimCityLocale.dat.
MAXIS_LOCALE_ARCHIVE = "simcitylocale.dat"
# Lower-case names of all the archives that the game supplies.
BASE_GAME_ARCHIVES = frozenset(
    MAXIS_LOAD_ARCHIVES + (MAXIS_LOCALE_ARCHIVE, "sounds.dat", "intro.dat", "loteditor.dat", "merged.dat")
)


def is_base_game_name(file_name):
    """True if the name of *file_name* is the name of a base-game archive. The folder is not checked."""
    return os.path.basename(str(file_name or "")).lower() in BASE_GAME_ARCHIVES


def _same_folder(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def is_protected_archive(file_path, maxis_folder=None):
    """True if *file_path* is a base-game archive of the install in *maxis_folder*.

    A file with the same name in another folder, for example the Plugins folder of the install, is not protected.
    Without *maxis_folder*, the name alone decides.
    """
    if not file_path or not is_base_game_name(file_path):
        return False
    if not maxis_folder:
        return True
    folder = os.path.dirname(os.path.abspath(file_path))
    if _same_folder(folder, maxis_folder):
        return True
    is_locale = os.path.basename(file_path).lower() == MAXIS_LOCALE_ARCHIVE
    return is_locale and _same_folder(os.path.dirname(folder), maxis_folder)


def is_base_game_entry(entry, maxis_folder=None):
    """True if *entry* comes from the game: a standard entry, or an entry of a protected archive."""
    return bool(getattr(entry, "bStandard", False)) or is_protected_archive(getattr(entry, "fileName", None), maxis_folder)
