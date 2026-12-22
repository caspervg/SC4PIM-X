"""Row-major 4x4 matrices for column vectors (m1 @ m2 applies m2 first); upload with transpose=GL_TRUE."""
import math

import numpy


_IDENTITY = numpy.identity(4, dtype=numpy.float64)


def identity():
    return _IDENTITY.copy()  # much faster than numpy.identity; render loops call this constantly


def translate(x, y, z):
    m = identity()
    m[0, 3], m[1, 3], m[2, 3] = x, y, z
    return m


def scale(x, y, z):
    m = identity()
    m[0, 0], m[1, 1], m[2, 2] = x, y, z
    return m


def _plane_rotation(degrees, i, j):
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    m = identity()
    m[i, i], m[i, j], m[j, i], m[j, j] = c, -s, s, c
    return m


def rotate_x(degrees):
    return _plane_rotation(degrees, 1, 2)


def rotate_y(degrees):
    return _plane_rotation(degrees, 2, 0)


def rotate_z(degrees):
    return _plane_rotation(degrees, 0, 1)


def rotate(degrees, x, y, z):
    """Axis-angle rotation; identity for a zero-length axis."""
    m = identity()
    length = math.sqrt(x * x + y * y + z * z)
    if length <= 1.0e-12:
        return m
    x, y, z = x / length, y / length, z / length
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    t = 1.0 - c
    m[:3, :3] = (
        (t * x * x + c, t * x * y - s * z, t * x * z + s * y),
        (t * x * y + s * z, t * y * y + c, t * y * z - s * x),
        (t * x * z - s * y, t * y * z + s * x, t * z * z + c),
    )
    return m


def ortho(left, right, bottom, top, near, far):
    m = scale(2.0 / (right - left), 2.0 / (top - bottom), -2.0 / (far - near))
    m[:3, 3] = (-(right + left) / (right - left), -(top + bottom) / (top - bottom), -(far + near) / (far - near))
    return m


def normal_matrix(modelview):
    """Inverse transpose of the upper-left 3x3; that 3x3 itself when singular."""
    upper = numpy.asarray(modelview)[0:3, 0:3]
    try:
        return numpy.linalg.inv(upper).T
    except numpy.linalg.LinAlgError:
        return upper
