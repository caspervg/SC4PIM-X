"""Unusual SC4Path text and catalog entries."""
from sc4pimx.SC4PathReader import (
    SC4PATH_GIDS,
    SC4PATH_TYPE,
    list_sc4path_entries,
    load_catalog_item,
    parse_sc4path,
)


def shown(data):
    path_file = parse_sc4path(data)
    return {
        "header": [path_file.version, path_file.normal_count, path_file.stop_count, path_file.terrain_key],
        "paths": [
            [p.name, list(p.comments), p.transport, p.path_number, p.entry_side, p.exit_side,
             p.junction_key, p.line_no, [[q.x_east, q.y_north, q.z_height, q.line_no] for q in p.points]]
            for p in path_file.paths
        ],
        "stops": [
            [s.name, list(s.comments), s.drive_side, s.transport, s.path_number, s.entry_side, s.exit_side,
             s.line_no, [s.point.x_east, s.point.y_north, s.point.z_height, s.point.line_no]]
            for s in path_file.stops
        ],
        "warnings": list(path_file.warnings),
        "has_paths": path_file.has_paths,
    }


def scenario_comments_between_the_fields_of_a_path():
    return shown("SC4PATHS\n1.0\n2\n0\n-- one\n1\n-- inside one\n1\n255\n255\n0\n"
                 "-- two\n2\n2\n255\n255\n0\n-- trailing\n\n")


def scenario_numbers_in_other_bases_and_signs():
    return shown("SC4PATHS\n1.2\n0x1\n0b0\n-3\n+7\n0o10\n255\n0xff\n1_0\n1\n1e0,-.5,+2\n")


def scenario_number_with_a_leading_zero():
    return shown("SC4PATHS\n1.0\n01\n0\n")


def scenario_not_a_number_and_infinite_coordinates():
    return shown("SC4PATHS\n1.0\n1\n0\n1\n1\n0\n2\n2\nnan,0,0\ninf,0,0\n")


def scenario_coordinate_with_four_parts():
    return shown("SC4PATHS\n1.0\n1\n0\n1\n1\n255\n255\n1\n0,0,0,0\n")


def scenario_negative_point_count():
    return shown("SC4PATHS\n1.0\n1\n0\n1\n1\n3\n1\n-4\n")


def scenario_fewer_paths_declared_than_written():
    return shown("SC4PATHS\n1.0\n0\n0\n1\n1\n255\n255\n0\n")


def scenario_byte_order_mark_before_the_header():
    return shown(b"\xef\xbb\xbfSC4PATHS\n1.0\n0\n0\n")


class Entry:
    def __init__(self, tgi, content=b"", **extra):
        self.tgi = tgi
        self.content = None
        self.rawContent = None
        self.data = content
        for name, value in extra.items():
            self.__dict__[name] = value

    def read_file(self, sc4, readWhole=True, decompress=False):
        self.content = self.data
        self.rawContent = self.data
        return True


class Dat:
    def __init__(self, entries):
        self.allEntries = entries


def scenario_entries_without_tgi_or_file_name():
    gid = SC4PATH_GIDS[0]
    items = list_sc4path_entries(Dat([
        object(),
        Entry(None),
        Entry((SC4PATH_TYPE, gid, 3)),
        Entry((SC4PATH_TYPE, gid, 1), fileName=None),
    ]))
    return [[item.hex_iid, item.file_name, item.error] for item in items]


def scenario_load_of_a_file_cut_short():
    entry = Entry((SC4PATH_TYPE, SC4PATH_GIDS[1], 1), b"SC4PATHS\n1.1\n1\n0\n0\n1\n")
    item = list_sc4path_entries(Dat([entry]))[0]
    load_catalog_item(item)
    return [item.error, item.path_file is None, sorted(item.transports), entry.content, entry.rawContent]


def scenario_load_of_an_empty_resource():
    entry = Entry((SC4PATH_TYPE, SC4PATH_GIDS[0], 1), b"")
    item = list_sc4path_entries(Dat([entry]))[0]
    load_catalog_item(item)
    load_catalog_item(item)
    return item.error
