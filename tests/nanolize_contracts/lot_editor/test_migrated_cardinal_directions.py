"""The cardinal labels of a T21 tile point at the city directions."""

import numpy
import pytest

from sc4pimx import SC4Matrix
from sc4pimx.SC4LotPreview import cardinal_label_points
from sc4pimx.SC4T21Data import t21_view_rotation


@pytest.mark.parametrize("tile_rot", range(4))
@pytest.mark.parametrize("flipped", (False, True))
@pytest.mark.parametrize("user_rot", range(4))
def test_the_t21_cardinal_labels_point_at_the_city_directions(tile_rot, flipped, user_rot):
    def on_screen(points, rotation2d):
        # As Draw2D: scale(s, -s, s) @ rotate_z(-90 * rotation2D)
        model = SC4Matrix.scale(1, -1, 1) @ SC4Matrix.rotate_z(-90.0 * rotation2d)
        return {label: tuple(numpy.round((model @ (x, y, 0, 1))[:2], 6)) for label, x, y in points}

    rotation2d = t21_view_rotation(user_rot, tile_rot, flipped)
    t21 = on_screen(cardinal_label_points(8, 8, 6.0, rotation2d - user_rot), rotation2d)
    # A normal lot shows the city frame in the view rotation of the user.
    assert t21 == on_screen(cardinal_label_points(8, 8, 6.0), user_rot)
