import numpy
import pytest

from sc4pimx.SC4LotPreview import TransformStack as PreviewStack
from sc4pimx.SC4Renderer import TransformStack

STACKS = [TransformStack, PreviewStack]


def matrix(rows):
    return numpy.array(rows, dtype=numpy.float64)


@pytest.mark.parametrize("stack_class", STACKS)
def test_new_stack_is_identity(stack_class):
    stack = stack_class()
    assert numpy.array_equal(stack.mvp, numpy.identity(4))
    assert numpy.array_equal(stack.normal_matrix, numpy.identity(3))


@pytest.mark.parametrize("stack_class", STACKS)
def test_translate_and_scale_post_multiply(stack_class):
    stack = stack_class()
    stack.translate(1.0, 2.0, 3.0)
    stack.scale(2.0, 4.0, 5.0)
    stack.translate(1.0, 1.0, 1.0)
    assert numpy.array_equal(stack.mvp, matrix(
        [[2, 0, 0, 3], [0, 4, 0, 6], [0, 0, 5, 8], [0, 0, 0, 1]]))


@pytest.mark.parametrize("stack_class", STACKS)
def test_rotate_turns_counterclockwise_about_any_axis_length(stack_class):
    stack = stack_class()
    stack.translate(10.0, 0.0, 0.0)
    stack.rotate(90.0, 0, 0, 5)
    assert numpy.allclose(stack.mvp, matrix(
        [[0, -1, 0, 10], [1, 0, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]))
    stack.load_identity()
    stack.rotate(90.0, 1, 0, 0)
    assert numpy.allclose(stack.mvp, matrix(
        [[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]]))


@pytest.mark.parametrize("stack_class", STACKS)
def test_neutral_operations_change_nothing(stack_class):
    stack = stack_class()
    stack.translate(1.0, 2.0, 3.0)
    before = stack.mvp.copy()
    stack.translate(0.0, 0.0, 0.0)
    stack.scale(1.0, 1.0, 1.0)
    stack.rotate(0.0, 0, 1, 0)
    stack.rotate(45.0, 0, 0, 0)
    assert numpy.array_equal(stack.mvp, before)


@pytest.mark.parametrize("stack_class", STACKS)
def test_projection_stays_on_the_left_and_survives_load_identity(stack_class):
    projection = numpy.diag((2.0, 3.0, 4.0, 1.0))
    model = [[1, 0, 0, 5], [0, 1, 0, 6], [0, 0, 1, 7], [0, 0, 0, 1]]
    stack = stack_class(projection, model)
    assert numpy.array_equal(stack.mvp, matrix(
        [[2, 0, 0, 10], [0, 3, 0, 18], [0, 0, 4, 28], [0, 0, 0, 1]]))
    stack.load_identity()
    assert numpy.array_equal(stack.mvp, projection)


@pytest.mark.parametrize("stack_class", STACKS)
def test_nested_push_restores_each_level_also_after_an_error(stack_class):
    stack = stack_class()
    stack.translate(1.0, 0.0, 0.0)
    outer = stack.mvp.copy()
    with stack.pushed():
        stack.scale(2.0, 2.0, 2.0)
        middle = stack.mvp.copy()
        with pytest.raises(KeyError):
            with stack.pushed():
                stack.rotate(30.0, 0, 1, 0)
                stack.translate(4.0, 5.0, 6.0)
                raise KeyError("boom")
        assert numpy.array_equal(stack.mvp, middle)
        with stack.pushed():
            stack.load_identity()
            assert numpy.array_equal(stack.mvp, numpy.identity(4))
        assert numpy.array_equal(stack.mvp, middle)
    assert numpy.array_equal(stack.mvp, outer)
    # The stack can be pushed again afterwards.
    with stack.pushed():
        stack.translate(0.0, 9.0, 0.0)
    assert numpy.array_equal(stack.mvp, outer)


@pytest.mark.parametrize("stack_class", STACKS)
def test_normal_matrix_is_the_inverse_transpose_of_the_current_model(stack_class):
    stack = stack_class(numpy.diag((7.0, 7.0, 7.0, 1.0)))
    stack.scale(2.0, 4.0, 5.0)
    assert numpy.allclose(stack.normal_matrix, numpy.diag((0.5, 0.25, 0.2)))
    # Translation and projection do not enter it.
    stack.translate(1.0, 2.0, 3.0)
    assert numpy.allclose(stack.normal_matrix, numpy.diag((0.5, 0.25, 0.2)))
    with stack.pushed():
        stack.scale(0.5, 0.25, 0.2)
        assert numpy.allclose(stack.normal_matrix, numpy.identity(3))
    assert numpy.allclose(stack.normal_matrix, numpy.diag((0.5, 0.25, 0.2)))
    stack.load_identity()
    stack.translate(0.0, 0.0, 0.0)
    assert numpy.allclose(stack.normal_matrix, numpy.identity(3))


@pytest.mark.parametrize("stack_class", STACKS)
def test_normal_matrix_of_a_flat_model_is_its_own_upper_block(stack_class):
    stack = stack_class()
    stack.scale(0.0, 2.0, 3.0)
    assert numpy.array_equal(stack.normal_matrix, numpy.diag((0.0, 2.0, 3.0)))


@pytest.mark.parametrize("stack_class", STACKS)
def test_unproject_maps_window_coordinates_to_object_coordinates(stack_class):
    viewport = (10, 20, 100, 200)
    stack = stack_class()
    assert stack.unproject(85.0, 70.0, 1.0, viewport) == pytest.approx((0.5, -0.5, 1.0))
    assert stack.unproject(10.0, 220.0, 0.0, viewport) == pytest.approx((-1.0, 1.0, -1.0))
    stack.scale(2.0, 4.0, 8.0)
    stack.translate(1.0, 1.0, 1.0)
    assert stack.unproject(60.0, 120.0, 0.5, viewport) == pytest.approx((-1.0, -1.0, -1.0))


@pytest.mark.parametrize("stack_class", STACKS)
def test_unproject_divides_by_w(stack_class):
    projection = numpy.diag((1.0, 1.0, 1.0, 2.0))
    stack = stack_class(projection)
    assert stack.unproject(100.0, 75.0, 0.75, (0, 0, 100, 100)) == pytest.approx((2.0, 1.0, 1.0))


@pytest.mark.parametrize("stack_class", STACKS)
@pytest.mark.parametrize("viewport", [(0, 0, 0, 100), (0, 0, 100, 0), (0, 0, -1, 100), (0, 0, 100, -1)])
def test_unproject_of_an_empty_viewport_is_the_origin(stack_class, viewport):
    assert stack_class().unproject(5.0, 5.0, 0.5, viewport) == (0.0, 0.0, 0.0)


@pytest.mark.parametrize("stack_class", STACKS)
def test_unproject_of_a_flat_transform_is_the_origin(stack_class):
    stack = stack_class()
    stack.scale(1.0, 0.0, 1.0)
    assert stack.unproject(5.0, 5.0, 0.5, (0, 0, 10, 10)) == (0.0, 0.0, 0.0)
