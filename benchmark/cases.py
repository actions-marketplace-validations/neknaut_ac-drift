"""Labelled examples: an edit to the criteria, a test file, and which of its tests are now stale.

The cases are small and written by hand. They catch regressions and show what kind of
change is found or missed; they do not predict accuracy on your repository. Tests that
are not listed in ``stale`` must not be reported. Do not drop a case because it fails.
"""
from typing import Dict, List, NamedTuple


class Case(NamedTuple):
    name: str
    old: str
    new: str
    files: Dict[str, str]
    stale: List[str]


CASES = [
    Case("threshold with a boundary test",
         "- AC1: Orders from 500,000đ get free shipping.", "- AC1: Orders from 300,000đ get free shipping.",
         {"tests/test_shipping.py": """
def test_free_shipping_at_threshold():
    assert shipping_fee(order(500_000)) == 0

def test_fee_just_below_free_shipping():
    assert shipping_fee(order(499_999)) == 30_000

def test_refund_large_order():
    assert refund(order(750_000)) == 750_000
"""}, ["test_free_shipping_at_threshold", "test_fee_just_below_free_shipping"]),
    Case("only one of two tests was updated",
         "- Orders from 500,000đ get free shipping.", "- Orders from 300,000đ get free shipping.",
         {"tests/test_shipping.py": """
def test_free_shipping_api():
    assert api.order(total=300_000).shipping == 0

def test_free_shipping_banner():
    assert banner() == 'Free shipping for orders from 500k'
"""}, ["test_free_shipping_banner"]),
    Case("percentage as a fraction",
         "- VIP members get a 30% discount.", "- VIP members get a 25% discount.",
         {"discount.test.ts": """
describe('discount', () => {
  it('gives VIP members a discount', () => {
    expect(discountRate(vip)).toBe(0.3);
  });
  it('gives guests nothing', () => {
    expect(discountRate(guest)).toBe(0);
  });
  it('limits retries', () => {
    expect(retryLimit()).toBe(30);
  });
});
"""}, ["gives VIP members a discount"]),
    Case("minutes in the criteria, seconds in the code",
         "- The session expires after 30 minutes of inactivity.", "- The session expires after 1 hour of inactivity.",
         {"session_test.go": """
func TestSessionExpires(t *testing.T) {
	if got := SessionTTL(); got != 1800 {
		t.Errorf("got %d", got)
	}
}

func TestSessionID(t *testing.T) {
	if len(NewSession().ID) != 32 {
		t.Fatal("bad id")
	}
}
"""}, ["TestSessionExpires"]),
    Case("unit changed, number kept",
         "- The login code expires after 5 minutes.", "- The login code expires after 5 hours.",
         {"LoginCodeTest.java": """
class LoginCodeTest {
  @Test
  void loginCodeExpires() {
    assertEquals(300, loginCode.expiresInSeconds());
  }

  @Test
  void loginCodeHasDigits() {
    assertEquals(6, loginCode.value().length());
  }
}
"""}, ["loginCodeExpires"]),
    Case("same duration in another unit is no change",
         "- The session expires after 60 minutes.", "- The session expires after 1 hour.",
         {"test_session.py": """
def test_session_expires():
    assert session_ttl() == 3600
"""}, []),
    Case("permission reversed",
         "- Guests can checkout.", "- Guests cannot checkout.",
         {"checkout_spec.rb": """
describe Checkout do
  it 'lets a guest checkout' do
    expect(checkout(guest)).to be_ok
  end

  it 'charges the card' do
    expect(charge(card)).to eq(:paid)
  end
end
"""}, ["lets a guest checkout"]),
    Case("inclusive limit became exclusive",
         "- Customers aged at least 18 can register.", "- Customers aged over 18 can register.",
         {"test_register.py": """
def test_customer_can_register_at_18():
    assert can_register(customer(age=18))

def test_customer_can_register_twice():
    assert register(customer(age=40), times=2).status == 409
"""}, ["test_customer_can_register_at_18"]),
    Case("limit moved by one, tests already updated",
         "- Passwords need at least 10 characters.", "- Passwords need at least 11 characters.",
         {"password.test.js": """
test('accepts passwords with 11 characters', () => {
  expect(valid('a'.repeat(11))).toBe(true);
});
test('rejects shorter passwords', () => {
  expect(valid('a'.repeat(10))).toBe(false);
});
"""}, []),
    Case("coupon renamed",
         '- The coupon "FREESHIP" waives the fee.', '- The coupon "SHIPFREE" waives the fee.',
         {"CouponTests.cs": """
public class CouponTests {
  [Fact]
  public void CouponWaivesFee() {
    Assert.Equal(0, Fee(coupon: "FREESHIP"));
  }
  [Fact]
  public void UnknownCouponIsRejected() {
    Assert.Throws<CouponError>(() => Fee(coupon: "NOPE"));
  }
}
"""}, ["CouponWaivesFee"]),
    Case("error message changed only in case",
         '- A wrong password shows "Invalid Password".', '- A wrong password shows "Invalid password".',
         {"login.spec.ts": """
test.describe('login', () => {
  test('wrong password', async ({ page }) => {
    await expect(page.getByText('Invalid Password')).toBeVisible();
  });
  test('wrong password on mobile', async ({ page }) => {
    await expect(page.getByText('Invalid password')).toBeVisible();
  });
});
"""}, ["wrong password"]),
    Case("short status inside another word",
         '- A paid order has the status "OK".', '- A paid order has the status "PAID".',
         {"test_order.py": """
def test_paid_order_status():
    assert pay(order()).status == 'OK'

def test_order_has_token():
    assert 'token' in pay(order()).payload
"""}, ["test_paid_order_status"]),
    Case("minimum and maximum swapped places",
         "- Upload between 10 and 50 photos per album.", "- Upload between 50 and 10 photos per album.",
         {"album_test.dart": """
void main() {
  test('album photo limits', () {
    expect(albumPhotoLimits(), [10, 50]);
  });
  test('album title', () {
    expect(album().title, 'Untitled');
  });
}
"""}, ["album photo limits"]),
    Case("criterion inserted, the rest renumbered",
         "- AC1: Orders from 500,000đ get free shipping.\n- AC2: Refunds are possible within 14 days.",
         "- AC1: Guests must confirm their email.\n- AC2: Orders from 500,000đ get free shipping.\n"
         "- AC3: Refunds are possible within 14 days.",
         {"test_shop.py": """
def test_free_shipping_order():
    assert shipping_fee(order(500_000)) == 0

def test_refund_within_14_days():
    assert refund(order(age_days=14)).ok
"""}, []),
    Case("rule in a table",
         "| Order total | Shipping fee |\n|---|---|\n| below 500,000 | 30,000 |\n\n- Refunds take 3 days.",
         "| Order total | Shipping fee |\n|---|---|\n| below 500,000 | 25,000 |\n\n- Refunds take 3 days.",
         {"FeeTest.php": """<?php
it('charges a shipping fee', function () {
  expect(shippingFee(100000))->toBe(30000);
});
it('formats an order number', function () {
  expect(orderNumber(7))->toBe('ORD-0007');
});
"""}, ["charges a shipping fee"]),
    Case("criterion removed",
         "- The code \"WELCOME10\" gives new customers 10% off.\n- Orders can be cancelled.",
         "- Orders can be cancelled.",
         {"FeeSpec.scala": """
class CouponSpec extends AnyFunSuite {
  test("welcome code for new customers") {
    assert(discount("WELCOME10", newCustomer) == 0.1)
  }
  test("orders can be cancelled") {
    assert(cancel(order).isCancelled)
  }
}
"""}, ["welcome code for new customers"]),
    Case("Vietnamese criteria, English tests",
         "- AC1: Đơn hàng từ 500.000đ được miễn phí vận chuyển.\n- AC2: Khách được thanh toán không cần tài khoản.",
         "- AC1: Đơn hàng từ 300.000đ được miễn phí vận chuyển.\n- AC2: Khách phải có tài khoản để thanh toán.",
         {"ShippingTest.kt": """
class ShippingTest {
  @Test fun `order ships free`() {
    assertEquals(0, shippingFee(order(500_000)))
  }
  @Test
  fun `guest checkout without account`() {
    assertTrue(checkout(guest).ok)
  }
  @Test
  fun `search finds products`() {
    assertEquals(3, search("shoe").size)
  }
}
"""}, ["order ships free", "guest checkout without account"]),
    Case("Gherkin feature file",
         "- A basket over 40 dollars ships free.", "- A basket over 60 dollars ships free.",
         {"features/basket.feature": """Feature: basket

  Scenario: basket ships free
    Given a basket of 41 dollars
    Then shipping is free

  Scenario: empty basket
    Given an empty basket
    Then checkout is disabled
"""}, ["basket ships free"]),
    Case("matching numbers in unrelated tests",
         "- Search results show 20 products per page.", "- Search results show 50 products per page.",
         {"tests/test_misc.py": """
def test_clock():
    assert parse_clock('20:20') == (20, 20)

def test_retry_backoff():
    assert backoff(attempt=5) == 20

def test_search_results_page_size():
    assert len(search('shoe').products) == 20
"""}, ["test_search_results_page_size"]),
    Case("several values in one table-driven test",
         "- Shipping costs 30,000đ, or 50,000đ for bulky items.", "- Shipping costs 30,000đ, or 70,000đ for bulky items.",
         {"test_fees.py": """
import pytest

@pytest.mark.parametrize('kind,fee', [
    ('normal', 30_000),
    ('bulky', 50_000),
])
def test_shipping_cost(kind, fee):
    assert shipping_cost(item(kind)) == fee

def test_shipping_address_is_required():
    assert ship(address=None).error == 'address'
"""}, ["test_shipping_cost"]),
    # Hard for text matching.
    Case("hard: value computed from a constant",
         "- Orders from 500,000đ get free shipping.", "- Orders from 300,000đ get free shipping.",
         {"tests/test_shipping.py": """
FREE_FROM = 500_000

def test_free_shipping_limit():
    assert shipping_fee(order(FREE_FROM)) == 0
"""}, ["test_free_shipping_limit"]),
    Case("hard: other words than the criteria",
         "- Guests can check out.", "- Only members can check out.",
         {"test_flow.py": """
def test_anonymous_purchase():
    assert buy(user=None).status == 200
"""}, ["test_anonymous_purchase"]),
    Case("hard: a condition was added",
         "- Members get free returns.", "- Members get free returns on their first order.",
         {"test_returns.py": """
def test_members_get_free_returns():
    assert return_fee(member, order_number=5) == 0
"""}, ["test_members_get_free_returns"]),
    Case("constant in a Java test class",
         "- Orders from 500,000đ get free shipping.", "- Orders from 300,000đ get free shipping.",
         {"ShippingTest.java": """
class ShippingTest {
  private static final int LIMIT = 500_000;
  private static final int RETRIES = 3;

  @Test
  void orderShipsFree() {
    assertEquals(0, shippingFee(order(LIMIT)));
  }

  @Test
  void orderShippingIsRetried() {
    assertEquals(RETRIES, ship(order(1)).attempts());
  }
}
"""}, ["orderShipsFree"]),
    Case("constant imported from a test helper",
         "- The session expires after 30 minutes.", "- The session expires after 15 minutes.",
         {"tests/constants.ts": "export const SESSION_TTL = 1800;\nexport const PAGE = 20;\n",
          "tests/session.test.ts": """
import { SESSION_TTL, PAGE } from './constants';

test('session expires', () => {
  expect(newSession().ttl).toBe(SESSION_TTL);
});
test('session list is paged', () => {
  expect(sessions().length).toBe(PAGE);
});
"""}, ["session expires"]),
    Case("constant imported from the product code follows the code",
         "- Orders from 500,000đ get free shipping.", "- Orders from 300,000đ get free shipping.",
         {"shop/config.py": "FREE_FROM = 500_000\n",
          "tests/test_shipping.py": """
from shop.config import FREE_FROM

def test_free_shipping_order():
    assert shipping_fee(order(FREE_FROM)) == 0
"""}, []),
    Case("table of test data in a constant",
         "- Shipping costs 30,000đ, or 50,000đ for bulky items.", "- Shipping costs 30,000đ, or 70,000đ for bulky items.",
         {"test_fees.py": """
FEES = [
    ('normal', 30_000),
    ('bulky', 50_000),
]

@pytest.mark.parametrize('kind,fee', FEES)
def test_shipping_cost(kind, fee):
    assert shipping_cost(item(kind)) == fee
"""}, ["test_shipping_cost"]),
    Case("a local variable hides the constant",
         "- Orders from 500,000đ get free shipping.", "- Orders from 300,000đ get free shipping.",
         {"test_shipping.py": """
total = 500_000

def test_free_shipping_order():
    total = 300_000
    assert shipping_fee(order(total)) == 0
"""}, []),
    Case("synonyms: basket and voucher",
         "- A voucher can be applied to the cart twice.", "- A voucher can not be applied to the cart twice.",
         {"coupon.test.js": """
test('coupon applied to basket twice', () => {
  expect(apply(apply(basket, code), code).ok).toBe(true);
});
test('basket is empty at first', () => {
  expect(basket.size).toBe(0);
});
"""}, ["coupon applied to basket twice"]),
    Case("synonyms: sign in and log in",
         "- Visitors must sign in to download invoices.", "- Visitors can download invoices with a link.",
         {"test_invoices.py": """
def test_login_needed_to_download_invoice():
    assert download_invoice(user=None).status == 401

def test_invoice_has_a_number():
    assert invoice().number
"""}, ["test_login_needed_to_download_invoice"]),
    Case("condition added, one test already covers it",
         "- Customers can cancel orders.", "- Customers can cancel orders before dispatch.",
         {"test_cancel.py": """
def test_customer_can_cancel_order():
    assert cancel(order(status='dispatched')).ok

def test_customer_cancel_order_before_dispatch():
    assert cancel(order(status='new')).ok

def test_customer_order_history():
    assert customer().orders == []
"""}, ["test_customer_can_cancel_order"]),
    Case("sentence only polished",
         "- Customers can cancel orders.", "- Customers can always cancel their orders.",
         {"test_cancel.py": """
def test_customer_can_cancel_order():
    assert cancel(order()).ok
"""}, []),
    Case("table-driven Go test",
         "- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.",
         {"shipping_test.go": """
func TestShippingFee(t *testing.T) {
	cases := []struct{ total, want int }{
		{50, 0},
		{20, 5},
	}
	for _, c := range cases {
		if got := ShippingFee(c.total); got != c.want {
			t.Errorf("fee(%d) = %d", c.total, got)
		}
	}
}

func TestPaymentRetries(t *testing.T) {
	if got := Retries(); got != 50 {
		t.Fatalf("retries = %d", got)
	}
}
"""}, ["TestShippingFee"]),
    Case("small limit in a named constant",
         "- Passwords must have at least 8 characters.", "- Passwords must have at least 12 characters.",
         {"tests/test_signup.py": """
def test_min_password_length():
    assert MIN_PASSWORD_LENGTH == 8

def test_page_size():
    assert PAGE_SIZE == 8

def test_signup_retries():
    assert SignupClient().retries == 8
"""}, ["test_min_password_length"]),
    Case("Jest describe.each table",
         "- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.",
         {"tests/shipping.test.js": """
describe.each([
  [49.99, 5],
  [50, 0],
])('order of %d', (total, fee) => {
  test('pays the right shipping fee', () => {
    expect(shippingFee(new Order(total))).toBe(fee);
  });
});

describe.each([
  [50, 'adult'],
])('person aged %i', (age, group) => {
  test('is put in the right group', () => {
    expect(ageGroup(age)).toBe(group);
  });
});
"""}, ["pays the right shipping fee"]),
    Case("cents next to a money limit",
         "- Orders over $1,000 need manager approval.", "- Orders over $2,000 need manager approval.",
         {"tests/test_approval.py": """
from decimal import Decimal

def test_order_just_over_the_limit_needs_approval():
    assert needs_approval(Order(total=Decimal("1000.01")))

def test_order_at_the_limit_does_not():
    assert not needs_approval(Order(total=999.99 + 0.01))

def test_exchange_rate():
    assert convert(1000.01, "EUR") == Decimal("920.01")
"""}, ["test_order_just_over_the_limit_needs_approval", "test_order_at_the_limit_does_not"]),
    Case("value set up in setUp",
         "- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.",
         {"tests/test_shipping.py": """
import unittest

class ShippingTest(unittest.TestCase):
    def setUp(self):
        self.big_cart = Cart()
        self.big_cart.add(Item(price=50))
        self.client = ApiClient(timeout=50)

    def test_free_shipping_for_big_cart(self):
        self.assertEqual(self.big_cart.shipping_fee(), 0)

    def test_shipping_quote_endpoint(self):
        self.assertEqual(self.client.get('/shipping/quote').status, 200)
"""}, ["test_free_shipping_for_big_cart"]),
    Case("value in a helper function",
         "- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.",
         {"tests/factories.py": """
def make_cart(total=50):
    return Cart(total=total)

def make_user(age=50):
    return User(age=age)
""", "tests/test_shipping.py": """
from tests.factories import make_cart, make_user

def test_free_shipping_on_default_cart():
    assert make_cart().shipping_fee() == 0

def test_user_can_order():
    assert make_user().can_order()
"""}, ["test_free_shipping_on_default_cart"]),
    Case("Jest beforeEach and an it.each table",
         "- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.",
         {"tests/shipping.test.js": """
let cart;
beforeEach(() => {
  cart = new Cart({ total: 50 });
});

test('big cart ships free', () => {
  expect(cart.shippingFee()).toBe(0);
});

it.each`
  total | fee
  ${50} | ${0}
  ${49} | ${5}
`('fee for $total', ({ total, fee }) => {
  expect(shippingFee(total)).toBe(fee);
});

test('orders list', () => {
  expect(listOrders({ pageSize: 20 }).length).toBe(20);
});
"""}, ["big cart ships free", "fee for $total"]),
    Case("duration counted in another unit",
         "- Returns are accepted within 2 weeks.", "- Returns are accepted within 30 days.",
         {"tests/test_returns.py": """
def test_return_window_in_days():
    assert RETURN_WINDOW_DAYS == 14

def test_upload_limit():
    assert MAX_UPLOAD_MB == 14

def test_cart_has_two_items():
    assert len(cart.items) == 2
"""}, ["test_return_window_in_days"]),
    Case("size written as a product",
         "- Uploads up to 5 MB are accepted.", "- Uploads up to 10 MB are accepted.",
         {"tests/test_uploads.py": """
def test_upload_limit_in_bytes():
    assert MAX_UPLOAD_BYTES == 5 * 1024 * 1024

def test_thumbnail_width():
    assert thumbnail(width=5).ok
"""}, ["test_upload_limit_in_bytes"]),
    Case("closing time of day",
         "- Support chat is open until 6 pm.", "- Support chat is open until 8 pm.",
         {"tests/test_support.py": """
from datetime import time

def test_support_chat_closes():
    assert support_chat.closes_at() == time(18, 0)

def test_support_chat_retries():
    assert support_chat.retries == 6
"""}, ["test_support_chat_closes"]),
    Case("value in a pytest fixture",
         "- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.",
         {"tests/conftest.py": """
import pytest

@pytest.fixture
def threshold_order():
    return order(total=50)
""", "tests/test_shipping.py": """
def test_free_shipping_at_threshold(threshold_order):
    assert shipping_fee(threshold_order) == 0

def test_paid_shipping_for_small_orders(small_order):
    assert shipping_fee(small_order) == 5
"""}, ["test_free_shipping_at_threshold"]),
]
