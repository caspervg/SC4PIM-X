import pytest

from sc4pimx.SC4CityContext import (
    EDGE_XMAX,
    EDGE_XMIN,
    EDGE_ZMAX,
    EDGE_ZMIN,
    MAT_DOOR,
    MAT_MARKING,
    PARKING_DEPTH_M,
    ROAD_AVENUE,
    ROAD_STREET,
    STYLE_CIVIC,
    STYLE_INDUSTRIAL,
    STYLE_MIXED,
    STYLE_SUBURBAN,
    STYLE_URBAN,
    TILE_M,
    generate_city_context,
    infer_context_levels,
    road_edges_from_flags,
)


def inside(inner, outer):
    return (
        outer.x0 - 1e-6 <= inner.x0
        and inner.x1 <= outer.x1 + 1e-6
        and outer.z0 - 1e-6 <= inner.z0
        and inner.z1 <= outer.z1 + 1e-6
    )


def marked_bays(scene, lot):
    """(x, z, row runs along x) of every bay between two neighbouring stall lines of one parking lot."""
    markings = [rect for rect in scene.detail_rects if rect.material == MAT_MARKING and inside(rect, lot)]
    rows = {}
    for rect in markings:
        if rect.z1 - rect.z0 == pytest.approx(PARKING_DEPTH_M):
            key = (True, round((rect.z0 + rect.z1) * 0.5, 3))
            rows.setdefault(key, []).append((rect.x0 + rect.x1) * 0.5)
        elif rect.x1 - rect.x0 == pytest.approx(PARKING_DEPTH_M):
            key = (False, round((rect.x0 + rect.x1) * 0.5, 3))
            rows.setdefault(key, []).append((rect.z0 + rect.z1) * 0.5)
    bays = []
    for (along_x, cross), lines in rows.items():
        lines.sort()
        for a, b in zip(lines, lines[1:]):
            middle = (a + b) * 0.5
            bays.append((middle, cross, True) if along_x else (cross, middle, False))
    return bays


def test_parking_cars_use_marked_bay_centers_and_orientation():
    placed = 0
    for style in (STYLE_SUBURBAN, STYLE_CIVIC, STYLE_INDUSTRIAL):
        for seed in range(4):
            scene = generate_city_context(2, 2, road_edges_from_flags(15), style, seed)
            for lot in scene.rects:
                if lot.material != "parking":
                    continue
                # A car body is the only vehicle-coloured block longer than 3.5 m.
                cars = [
                    box
                    for box in scene.detail_boxes
                    if box.material.startswith("vehicle_")
                    and max(box.x1 - box.x0, box.z1 - box.z0) > 3.5
                    and box.x1 > lot.x0
                    and box.x0 < lot.x1
                    and box.z1 > lot.z0
                    and box.z0 < lot.z1
                ]
                bays = marked_bays(scene, lot)
                for car in cars:
                    x, z = (car.x0 + car.x1) * 0.5, (car.z0 + car.z1) * 0.5
                    matches = [bay for bay in bays if (x, z) == pytest.approx((bay[0], bay[1]), abs=1e-3)]
                    assert len(matches) == 1
                    # Stalls run across their row, and so does the parked car.
                    row_along_x = matches[0][2]
                    assert (car.z1 - car.z0 > car.x1 - car.x0) == row_along_x
                    placed += 1
    assert placed


def junctions(scene):
    """Road tiles with four road neighbours close to the lot, with the kinds of their two corridors."""
    roads = set(scene.road_tiles)
    profiles = {(axis, coordinate): kind for axis, coordinate, kind in scene.road_profiles}
    for tx, tz in scene.road_tiles:
        if max(0, -tx, tx - scene.lot_w + 1, -tz, tz - scene.lot_d + 1) > 4:
            continue
        if {(tx, tz - 1), (tx, tz + 1), (tx - 1, tz), (tx + 1, tz)} <= roads:
            yield tx, tz, profiles.get(("h", tz)), profiles.get(("v", tx))


def zebra_stripes(scene, x0, z0, x1, z1):
    return [
        rect
        for rect in scene.detail_rects
        if rect.material == MAT_MARKING
        and min(rect.x1 - rect.x0, rect.z1 - rect.z0) == pytest.approx(0.50)
        and x0 <= rect.x0
        and rect.x1 <= x1
        and z0 <= rect.z0
        and rect.z1 <= z1
    ]


def test_crosswalks_are_scaled_and_oriented_per_connected_approach():
    checked = 0
    for seed in range(12):
        scene = generate_city_context(1, 1, road_edges_from_flags(15), STYLE_URBAN, seed)
        for tx, tz, hkind, vkind in junctions(scene):
            if (hkind, vkind) != (ROAD_STREET, ROAD_STREET):
                continue
            x, z = tx * TILE_M, tz * TILE_M
            stripes = zebra_stripes(scene, x, z, x + TILE_M, z + TILE_M)
            horizontal = [rect for rect in stripes if rect.x1 - rect.x0 > rect.z1 - rect.z0]
            vertical = [rect for rect in stripes if rect.z1 - rect.z0 > rect.x1 - rect.x0]
            assert len(horizontal) == len(vertical) == 16
            assert all(max(rect.x1 - rect.x0, rect.z1 - rect.z0) == pytest.approx(2.6) for rect in stripes)
            # Perpendicular bars never overlap into a lattice.
            assert all(
                a.x1 <= b.x0 or b.x1 <= a.x0 or a.z1 <= b.z0 or b.z1 <= a.z0 for a in horizontal for b in vertical
            )
            center_x, center_z = x + TILE_M / 2, z + TILE_M / 2
            assert all(not (rect.x0 < center_x < rect.x1 and rect.z0 < center_z < rect.z1) for rect in stripes)
            checked += 1
    assert checked


def test_crosswalks_do_not_decorate_the_internal_seam_of_a_paired_avenue():
    checked = 0
    for seed in range(40):
        scene = generate_city_context(1, 1, road_edges_from_flags(15), STYLE_URBAN, seed)
        profiles = {(axis, coordinate): kind for axis, coordinate, kind in scene.road_profiles}
        for tx, tz, hkind, vkind in junctions(scene):
            if hkind != ROAD_AVENUE or vkind != ROAD_STREET or profiles.get(("h", tz + 1)) != ROAD_AVENUE:
                continue
            seam_z = (tz + 1) * TILE_M
            x = tx * TILE_M
            stripes = zebra_stripes(scene, x, seam_z - TILE_M, x + TILE_M, seam_z + TILE_M)
            assert stripes
            north_south_bars = [rect for rect in stripes if rect.z1 - rect.z0 > rect.x1 - rect.x0]
            assert north_south_bars
            assert all(rect.z1 <= seam_z - 3.0 or rect.z0 >= seam_z + 3.0 for rect in north_south_bars)
            checked += 1
    assert checked


def road_adjacent_sides(scene, parcel):
    roads = set(scene.road_tiles)
    tx0, tz0 = int(parcel.x0 / TILE_M), int(parcel.z0 / TILE_M)
    tx1, tz1 = int(parcel.x1 / TILE_M), int(parcel.z1 / TILE_M)
    sides = set()
    if any((tx0 - 1, tz) in roads for tz in range(tz0, tz1)):
        sides.add(EDGE_XMIN)
    if any((tx1, tz) in roads for tz in range(tz0, tz1)):
        sides.add(EDGE_XMAX)
    if any((tx, tz0 - 1) in roads for tx in range(tx0, tx1)):
        sides.add(EDGE_ZMIN)
    if any((tx, tz1) in roads for tx in range(tx0, tx1)):
        sides.add(EDGE_ZMAX)
    return sides


def door_faces(scene, parcel, door):
    """The sides of the parcel's buildings whose wall the door stands 0.04 m in front of."""
    xs = [point[0] for point in door.points]
    zs = [point[2] for point in door.points]
    faces = set()
    for box in scene.boxes:
        if not inside(box, parcel):
            continue
        if box.z0 <= min(zs) and max(zs) <= box.z1:
            if all(x == pytest.approx(box.x0 - 0.04) for x in xs):
                faces.add(EDGE_XMIN)
            if all(x == pytest.approx(box.x1 + 0.04) for x in xs):
                faces.add(EDGE_XMAX)
        if box.x0 <= min(xs) and max(xs) <= box.x1:
            if all(z == pytest.approx(box.z0 - 0.04) for z in zs):
                faces.add(EDGE_ZMIN)
            if all(z == pytest.approx(box.z1 + 0.04) for z in zs):
                faces.add(EDGE_ZMAX)
    return faces


def test_frontage_metadata_places_primary_door_on_the_street_face():
    single_frontage = set()
    for seed in range(8):
        scene = generate_city_context(1, 1, road_edges_from_flags(15), STYLE_MIXED, seed)
        doors = [quad for quad in scene.detail_quads if quad.material == MAT_DOOR]
        assert doors
        for parcel in scene.rects:
            if parcel.material != "yard":
                continue
            sides = road_adjacent_sides(scene, parcel)
            for door in doors:
                if not all(
                    parcel.x0 <= point[0] <= parcel.x1 and parcel.z0 <= point[2] <= parcel.z1 for point in door.points
                ):
                    continue
                faces = door_faces(scene, parcel, door)
                assert faces & sides
                if len(sides) == 1:
                    single_frontage |= sides
    assert single_frontage == {EDGE_XMIN, EDGE_XMAX, EDGE_ZMIN, EDGE_ZMAX}
    assert infer_context_levels((2,), ((8.0, 9.0, 8.0),)) == ("low", "low")
