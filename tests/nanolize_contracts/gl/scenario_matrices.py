import numpy

from sc4pimx.SC4Renderer import TransformStack


def rounded(values):
    return (numpy.round(numpy.asarray(values, dtype=numpy.float64), 6) + 0.0).tolist()


def scenario_oblique_axis_rotation():
    stack = TransformStack()
    stack.rotate(37.5, 1.0, 2.0, -3.0)
    return rounded(stack.mvp), rounded(stack.normal_matrix)


def scenario_lot_camera_chain():
    stack = TransformStack(numpy.diag((0.0125, 0.0125, -0.000025, 1.0)))
    stack.scale(2.0, 2.0, -2.0)
    stack.translate(-5.0, -3.0, -7.0)
    stack.rotate(45.0, 1, 0, 0)
    stack.rotate(67.5, 0, 1, 0)
    point = stack.unproject(400.0, 300.0, 0.5, (0, 0, 800, 600))
    return rounded(stack.mvp), rounded(stack.normal_matrix), rounded(point)


def scenario_normal_matrix_of_a_sheared_model():
    model = [[1.0, 0.5, 0.0, 3.0], [0.0, 1.0, 0.25, 4.0], [0.0, 0.0, 2.0, 5.0], [0.0, 0.0, 0.0, 1.0]]
    return rounded(TransformStack(model=model).normal_matrix)


def scenario_unproject_text_viewport_values():
    return rounded(TransformStack().unproject(7.5, 2.5, 0.75, ("0", "0", "10", "10")))
