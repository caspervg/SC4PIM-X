from sc4pimx.SC4Constants import RKT0, RKT3
from sc4pimx.SC4PIMApp import model_state_choices


def test_model_choices_count_the_states_of_rkt4_records():
    # State 0 has two RKT3 records (5 + 5 values each), state 1 has one RKT0 record (5 + 3 values).
    rkt3 = [RKT3, 1, 2, 3, 4, 5]
    rkt4 = [0, 0, 0, 0, *rkt3, 0, 0, 0, 0, *rkt3, 1, 0, 0, 0, RKT0, 1, 2, 3]
    assert model_state_choices(rkt4) == [('Model #0', 0), ('Model #1', 1)]
    assert model_state_choices(None) == []
