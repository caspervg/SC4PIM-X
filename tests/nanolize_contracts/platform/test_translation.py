import pytest


@pytest.fixture
def data_dir(monkeypatch, tmp_path):
    """A user with no config.toml, so the factory language (English) applies."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path / "sc4pimx"


def test_bundled_languages_and_their_menu_names(data_dir):
    from sc4pimx import translation

    assert translation.DEFAULT_LANGUAGE == "en"
    assert translation.available_languages() == ["de", "en", "es", "fr"]
    assert translation.language_display_name("en") == "English"
    assert translation.language_display_name("de") == "Deutsch"
    assert translation.language_display_name("zz") == "zz"


def test_a_user_language_file_wins_over_the_bundled_one(data_dir):
    from sc4pimx import translation

    lang = data_dir / "lang"
    lang.mkdir(parents=True)

    (lang / "de.toml").write_text('[meta]\nName = "  Mein Deutsch  "\n', encoding="utf-8")
    assert translation.language_display_name("de") == "Mein Deutsch"

    (lang / "de.toml").write_text("not valid toml =", encoding="utf-8")
    assert translation.language_display_name("de") == "Deutsch"

    (lang / "de.toml").write_text("", encoding="utf-8")
    assert translation.language_display_name("de") == "de"

    (lang / "xx.toml").write_text('[meta]\nName = "Mine"\n', encoding="utf-8")
    assert translation.language_display_name("xx") == "Mine"
    assert translation.available_languages() == ["de", "en", "es", "fr"]

    for unusable in ('[meta]\nName = "   "\n', "[meta]\nName = 3\n", "meta = 3\n", "not valid toml ="):
        (lang / "xx.toml").write_text(unusable, encoding="utf-8")
        assert translation.language_display_name("xx") == "xx"


def test_english_strings_used_by_other_parts_of_the_program(data_dir):
    from sc4pimx import translation as t

    assert t.dialogOK == "OK"
    assert t.dialogCancel == "Cancel"
    assert t.propEditEntryTitle == "Edit value"
    assert t.compactingMegaPackMsg == "Compacting mega pack"
    assert t.genDirectoryMsg % "a.dat" == "Generating directory of a.dat"
    assert t.startupScanningFolder % "x" == "Scanning folder: x"
    assert t.startupBuildingFileList == "Building file list..."
    assert t.startupLoadingFolder % ("x", 1, 2) == "Loading x  (1 / 2 files)"
    assert t.startupFinalizing == "Finalizing data..."
    assert t.startupEntriesLoaded % 3 == "3 entries loaded"
    assert t.startupBuildingResourceIndex == "Building resource index..."
    assert t.startupEntryProgress % (1, 2) == "1 / 2 entries"
    assert t.LEXTransitSwitchEditorTitle == "Transit Switch Points"
    assert t.categoryLocalized[0x0C8FBB55] == "Building"
    assert t.categoryLocalized[0x0C8FBB86] == "Residential"


def test_english_t21_word_lists(data_dir):
    from sc4pimx import translation as t

    assert t.LEXT21ColumnAll == "All"
    assert t.LEXT21FlipShort == ["Any", "Flipped", "Unflipped"]
    assert t.LEXT21FlipNames == ["Flipped and unflipped", "Flipped only", "Unflipped only"]
    assert t.LEXT21WealthNames == ["None", "$", "$$", "$$$"]
    assert t.LEXT21ZoneCodes == [
        "None", "R-L", "R-M", "R-H", "C-L", "C-M", "C-H", "Ag",
        "I-M", "I-H", "Military", "Airport", "Seaport", "Spaceport", "Landfill", "Plopped",
    ]
    assert t.LEXT21ZoneLabels == [
        "None", "Low", "Medium", "High", "Low", "Medium", "High", "Agriculture",
        "Medium", "High", "Military", "Airport", "Seaport", "Spaceport", "Landfill", "Plopped",
    ]
    assert t.LEXT21WhyPattern % (1, 2) == "pattern off at (1, 2)"
    assert t.LEXT21WhyZone % "R-L" == "zone R-L not listed"
    assert t.LEXT21WhyWealth % "$" == "wealth $ not listed"
    assert t.LEXT21WhyRotation % 3 == "rotation 3 masked"
    assert t.LEXT21WhyFlip == ["unflipped", "flipped"]
    assert t.LEXT21WhySlope % 1.5 == "slope 1.5 out of range"
