"""The archives of the SimCity 4 install, which the app reads but never writes."""
import ntpath
import os

# In the game's load order.
MAXIS_LOAD_ARCHIVES = ('simcity_1.dat', 'simcity_2.dat', 'simcity_3.dat', 'simcity_4.dat', 'simcity_5.dat',
                       'ep1.dat', 'sound.dat')
# Kept in a language folder of the install.
MAXIS_LOCALE_ARCHIVE = 'simcitylocale.dat'
BASE_GAME_ARCHIVES = frozenset(
    MAXIS_LOAD_ARCHIVES + (MAXIS_LOCALE_ARCHIVE, 'sounds.dat', 'intro.dat', 'loteditor.dat', 'merged.dat'))


def is_base_game_name(file_name):
    # ntpath splits "\" and "/", so Windows paths work everywhere.
    return ntpath.basename(str(file_name or '')).lower() in BASE_GAME_ARCHIVES


def is_protected_archive(file_path, maxis_folder=None):
    """True for a base-game archive of the install in *maxis_folder*; without a folder the name alone decides."""
    if not file_path or not is_base_game_name(file_path):
        return False
    if not maxis_folder:
        return True
    install = os.path.normcase(os.path.abspath(maxis_folder))
    folder = os.path.dirname(os.path.abspath(file_path))
    if os.path.normcase(folder) == install:
        return True
    is_locale = os.path.basename(file_path).lower() == MAXIS_LOCALE_ARCHIVE
    return is_locale and os.path.normcase(os.path.dirname(folder)) == install


def is_base_game_entry(entry, maxis_folder=None):
    return bool(getattr(entry, 'bStandard', False)) or is_protected_archive(
        getattr(entry, 'fileName', None), maxis_folder)
