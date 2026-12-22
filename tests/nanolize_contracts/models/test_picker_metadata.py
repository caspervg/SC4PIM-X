"""Migrated from tests/test_sc4path_picker.py, through the public thumbnail worker."""
from sc4pimx.SC4PathPicker import populate_sc4path_cache_worker
from sc4pimx.SC4PathReader import SC4PathCatalogItem, SC4PathFile


def test_path_picker_metadata_includes_file_and_warning_text():
    item = SC4PathCatalogItem(
        iid=0x1234,
        gid=0,
        file_name=r"C:\Plugins\NetworkAddon.dat",
        path_file=SC4PathFile(
            version="1.2",
            normal_count=0,
            stop_count=0,
            terrain_key=0,
            warnings=("Line 10: first warning", "Line 20: second warning"),
        ),
    )

    md = populate_sc4path_cache_worker(item)[0]

    assert md["file_name"] == r"C:\Plugins\NetworkAddon.dat"
    assert md["warnings"] == 2
    assert md["warning_text"] == "Line 10: first warning\nLine 20: second warning"
