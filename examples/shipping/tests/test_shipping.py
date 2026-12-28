import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shipping import can_checkout, shipping_fee  # noqa: E402


def test_free_shipping_at_threshold():
    assert shipping_fee(50) == 0


def test_fee_just_below_threshold():
    assert shipping_fee(49) == 5


def test_flat_fee_for_small_orders():
    assert shipping_fee(12) == 5


def test_guest_checkout_allowed():
    assert can_checkout(user=None) is True


def test_coupon_waives_fee():
    assert shipping_fee(20, coupon="FREESHIP") == 0
