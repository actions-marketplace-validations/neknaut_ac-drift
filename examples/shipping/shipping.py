"""Checkout rules, written for the *old* acceptance criteria."""

FREE_SHIPPING_FROM = 500_000
FLAT_FEE = 30_000
FREE_SHIPPING_COUPON = "FREESHIP"


def shipping_fee(order_total, coupon=None):
    if coupon == FREE_SHIPPING_COUPON:
        return 0
    if order_total >= FREE_SHIPPING_FROM:
        return 0
    return FLAT_FEE


def can_checkout(user):
    return True  # guests are allowed
