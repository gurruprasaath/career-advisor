import pytest
from app.core.plan_rules import (MIN_STEP_WEEKS, formula_weeks, max_step_weeks, max_total_weeks)

def test_caps_scale_with_hours():
    assert max_step_weeks(10) == 8 and max_step_weeks(20) == 8
    assert max_step_weeks(3) == pytest.approx(80 / 3)
    assert max_total_weeks(10) == 40 and max_total_weeks(3) == pytest.approx(400 / 3)

def test_hours_below_one_count_as_one():
    assert max_step_weeks(0) == max_step_weeks(1) == 80

def test_formula_weeks_values():
    assert formula_weeks(4, 10) == 3.0 and formula_weeks(4, 5) == 6.0
    assert formula_weeks(0, 10) == 0.8  # zero sub-topics count as one: 0.75 rounds to 0.8

def test_formula_weeks_always_fits_the_step_cap():
    for hours in (1, 3, 10, 60):
        for n in range(0, 9):
            assert MIN_STEP_WEEKS <= formula_weeks(n, hours) <= max_step_weeks(hours)
