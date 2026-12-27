import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shipping import can_checkout, shipping_fee  # noqa: E402


def test_free_shipping_at_threshold():
    assert shipping_fee(500_000) == 0


def test_fee_just_below_threshold():
    assert shipping_fee(499_999) == 30_000


def test_flat_fee_for_small_orders():
    assert shipping_fee(120_000) == 30_000


def test_guest_checkout_allowed():
    assert can_checkout(user=None) is True


def test_coupon_waives_fee():
    assert shipping_fee(50_000, coupon="FREESHIP") == 0
