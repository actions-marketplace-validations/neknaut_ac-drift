# How it works

ac-drift is a text matcher, not a test runner. It never executes your code; it reads the
criteria and the test files and scores how strongly each test points at something that
changed.

## 1. Criteria

Both versions are split into criteria ([formats](writing-criteria.md)) and paired:
first by identical text, then by ID and wording together. The same ID is a strong hint, but a
nearly identical text (75%) under a new number wins over an unrelated text under the old one.
Without IDs, 50% similarity is enough. Each pair
is *unchanged*, *changed*, *removed* (old only) or *added* (new only).

For every changed or removed criterion it records what disappeared:

- **numbers**: values in the old text that are not in the new one, with the forms code
  may use (`30%` → `30`, `0.3`; `30 minutes` → `30`, `1800`, `1800000`; `2 weeks` → `14` days; `$1.5k` → `1500` and
  `150000` cents; `eight` → `8`);
- **strings**: quoted text that is gone;
- **words**: keywords (synonyms such as guest/anonymous/visitor or checkout/purchase count as
  one word) that are gone from the whole new document (a word that moved to
  another criterion is not "removed").

Times are compared as times: "60 minutes" → "1 hour" is no change, "30 minutes" → "30 seconds"
is. When only the numbers differ, or the same number of values were removed and added, they are
paired in order, which is how a finding can suggest `50 → 35`.

Some rules change without losing a value. ac-drift also notes:

- a **negation or restriction** that came or went: `not`, `cannot`, `without`, `only`, `except` …;
- a **comparison** with another meaning: `at least 18` → `over 18`. `from 18` → `at least 18`
  is the same rule;
- a **new condition**: words were only added.

## 2. Tests

Test files are found by name (`test_*.py`, `tests.py`, `*_test.go`, `*.test.ts`, `*.cy.tsx`,
`*Test.java`, `*_spec.rb`, `*_test.exs`, `*_test.cc`, `*.feature` …) or by folder (`tests/`,
`spec/`, `__tests__/` …). "test" has to be a whole part of the name: `ab_testing.py` is not one.
Rust source files are read when they hold a `#[cfg(test)]` module, and then only that module.
Test data counts too: JSON, YAML, CSV, TSV and TOML files in a `fixtures/`, `testdata/` or
`cases/` folder, and Jest snapshots in `__snapshots__/`, each as one unit named "(data) file".
`--include` and `--exclude` override this.

Each file is split into individual tests: Python `def test_*` (with decorators such as
`@pytest.mark.parametrize`), JavaScript, Dart, Pest, ScalaTest and Kotest `it`/`test` calls,
Go `func Test*`, methods annotated with `@Test`, `[Fact]`, `#[test]` and similar, RSpec
`it … do`, Elixir `test "…" do`, Spock `def "…"()`, GoogleTest `TEST(…)` and Catch2
`TEST_CASE(…)`, Jest/Vitest `it.each` tables, and Gherkin scenarios. The rows of a
`describe.each` table count at every test inside that `describe`.
Lines outside any test form one extra unit, "(module level)", for shared constants and
fixtures. `conftest.py` files are scanned too, wherever they are.

For every line it extracts numeric literals (`1_500`, `1.5e3`, `1500L`, `50u32`), products of
literals (`30 * 60`, `5 * 1024 * 1024`), string literals,
and numbers written inside strings (`'Free shipping over $1.5k'`). Comments do not count (`#`,
`//` and `/* … */` on one line), except PHPUnit's `@testWith` data. A line is *strong* when
it is an assertion (`assert`, `expect`, `toBe`, `assertEquals`, `t.Errorf` …) or test data
(decorators, annotations, Gherkin `Then` steps and tables, and rows of a table-driven test
such as `{50, 0},` or `(50, 0),` that hold nothing but literals).

Constants are followed: if a test uses `FREE_FROM` and the file says `FREE_FROM = 1_500`
(also as a class field, `self.x` in a setup method, RSpec `let`, or a table of test data), the
value counts at the line that uses it. Upper-case constants are also followed into another test
file, such as `tests/constants.py`, when the test file imports them. Constants imported from
product code are not: they change together with the code.

pytest fixtures are followed the same way: the values in a `@pytest.fixture` (its body and
`params=[…]`) count at the tests that take the fixture as a parameter, in the same file or
below the `conftest.py` that defines it. `@pytest.fixture(name="…")` is understood.

Setup code is followed per variable: `self.cart = Cart(total=50)` in `setUp` (or
`setup_method`, Jest/Mocha `beforeEach`/`beforeAll`, JUnit `@BeforeEach`/`@Before`, NUnit
`[SetUp]`, RSpec `before` and `let`) counts at the tests that use `cart`, and so do later lines
in the setup such as `self.cart.add(Item(price=50))`. Helper functions outside the tests
(`def make_cart(total=50)`, `const makeCart = (total = 50) => …`, `private Cart cartOf()`,
`func newCart()`) count at the tests that call them, also when imported from another test file
by name. A report line shows where the value came from: `[cart: setup line 5]`,
`[make_cart: helper line 1]`.

## 3. Scoring

| Evidence | Points |
|---|---|
| removed value on a strong line | 4 |
| removed value on another line | 2 |
| removed value ±1 on a strong line (boundary test) | 3 |
| removed value ±1 on another line | 1 |
| removed string on a strong line / another line | 4 / 2 |
| removed value in the test's name | 3 |
| removed word in the test's name | 2 each, at most 4 |
| removed word in the test's body | 1 each, at most 2 |
| words shared with the old criterion | 1 each, at most 3 |
| nothing above, but the rule was negated, compared differently or got a new condition, and the test's name shares two words with it | 2 |

A value is not counted when the line asserts that it passes or fails the rule (`is True`,
`toBe(false)`, `assertFalse`, `assert not` …) and that outcome is right under the new
criterion but wrong under the old one. With "at least 10" changed to "at least 11",
`expect(valid('a'.repeat(10))).toBe(false)` already follows the new rule. This needs one plain
comparison (at least, more than, at most, less than) used by both versions.

Values under 10, values that still appear elsewhere in the new criteria, and values in a test
that already contains the replacement count half; the last kind is never **high**. After a
changed comparison, the unchanged number counts 2 on a strong line and 1 elsewhere, at most
**medium**. After a new condition, a test is **medium** when its
name covers at least three quarters of the old rule's words and it does not mention the
condition yet; otherwise it is at most **low**.
Literal evidence is capped at 8. A test with only word evidence needs at least two shared
words to be considered at all.

Totals map to confidence: **high** 6+, **medium** 4–5, **low** 2–3. Then three caps apply:

- a test that shares **no** words with the criterion is at most **low**: a matching `30`
  in a chess clock test is not about a session timeout;
- a test that shares **one** word, and has no removed word in its name, is at most
  **medium**;
- the "(module level)" and "(whole file)" units are at most **medium**.

The default `--min-confidence medium` hides low findings.

In a large suite a common value, such as exit code `0` or `"http"`, can match hundreds of
tests. When one change would report more than 20 tests at **medium** or above, the report
splits them. A test that something else ties to the criterion is shown in full, first: a word
of the criterion that few tests use (at most 5% of them, or 20), an identifier it names
(`URLField`, `no_args_is_help`), or two of its words in the test's name. Words inside a quoted
value, and the words that name a value ("status code 403"), tie nothing. The rest are listed
as file and line (`"tied": false` in the JSON). None is hidden: a stale test need not share
more with the rule than the value.

### Units and names

Durations, sizes and times of day are compared in every unit code uses: "2 weeks" also matches
`14` (days), "5 MB" matches `5_242_880`, `5_000_000` and `5 * 1024 * 1024`, and "6 pm" matches
`time(18, 0)` or `"18:00"`. When a name carries a unit (`RETURN_DAYS`, `TTL_MS`,
`timeoutSeconds`), a value counted in that unit is stronger evidence, and one counted in another
unit (`TTL_SECONDS == 30` for "30 minutes") does not count.

A literal bound to a name (`age=50`, `pageSize: 50`, `"timeout": 50`) is about that name. When
the criterion's number has a unit the name cannot have (an amount, a percentage, a duration, a
size) and the criterion does not use the name's words, the literal does not count. "Riders
less than 30 ride free" has no unit, so `fare(age=30)` still does.

The other way round, a small number (under 10) counts in full when it is set to or compared with
a name that uses the criterion's words: `MIN_PASSWORD_LENGTH == 8`, `len(password) >= 8` and
`assertEqual(PASSWORD_MIN, 8)` for "passwords of at least 8 characters", but not
`PAGE_SIZE == 8`.

Next to a limit, a test checks the values just inside and outside it: `49` and `51` for 50.
For an amount of money that is a cent as well, so `999.99` and `Decimal("1000.01")` count as
boundary tests of "orders over $1,000".

Tests that check the old rule on purpose can be marked with an `ac-drift: ignore` comment; see
[Keeping a test that checks the old rule](../README.md#keeping-a-test-that-checks-the-old-rule).

## 4. Untested values

For changed and added criteria, any new value or string that appears in no test at all is
listed as *untested*: the behaviour changed, and nothing checks the new version yet.

## What it cannot see

- Values computed at run time, values from factories in product code, and mocks built elsewhere.
- Data files outside a fixtures folder, and files over 200 KB (recordings, dumps).
- A rewrite that shares no numbers, strings or distinctive words with the tests.

The [Claude Code skill](../skills/ac-drift/SKILL.md) covers these by having an agent read
each flagged test and search for the rest.

## Measuring it

`python benchmark/run.py` runs ac-drift on small labelled cases in
[`benchmark/cases.py`](../benchmark/cases.py) and lists every wrong report and every miss. At
the default confidence it finds 41 of 41 stale tests with no wrong report over 43 cases. We
wrote these cases ourselves, many of them from bugs and gaps we then fixed, so read the numbers as a regression
check and not as the accuracy to expect on your code. New cases, above all ones that fail, are
welcome.

### On real releases

`python benchmark/releases.py` runs ac-drift on eleven behaviour changes of Django, Werkzeug,
Click and FastAPI, each between two releases from PyPI. The criteria are written from the
release notes; the truth is the old tests that asserted the old behaviour and that the project
changed or removed, picked by hand. Measured on 2026-12-31:

| Change | Stale tests found | Other reports in full | Listed briefly |
|---|---|---|---|
| Django 5.2: PBKDF2 iterations | 3 of 3 | 0 | 0 |
| Django 3.0: `X_FRAME_OPTIONS` default | 2 of 2 | 7 | 0 |
| Django 6.0: `URLField` default scheme | 3 of 3 | 12 | 186 |
| Click 8.2: exit code of `no_args_is_help` | 1 of 1 | 1 | 37 |
| Werkzeug 2.3: PBKDF2 iterations | 1 of 1 | 0 | 0 |
| Werkzeug 2.1: relative `Location` header | 0 of 3 | 1 | 0 |
| Django 3.0: PBKDF2 iterations | 3 of 3 | 0 | 0 |
| Werkzeug 3.0: default password hash | 1 of 1 | 1 | 0 |
| Django 5.0: logout needs POST | 0 of 2 | 108 | 447 |
| Werkzeug 0.15: routing redirect code | 1 of 1 | 2 | 0 |
| FastAPI 0.122: 401 without credentials | 20 of 20 (10 in the brief list) | 0 | 30 |

The rule for floods was designed with these at hand, so they show what it does on known
cases, not what to expect on yours. Other reports include tests that use the value on purpose
(`method="pbkdf2"`, `override_settings(X_FRAME_OPTIONS="SAMEORIGIN")`).

What this says:

- Here every stale test that writes the old value is found. Some of them share nothing else
  with the rule, so go through the brief list too.
- A rule that changes only words ("absolute" to "relative") is not found: nothing literal
  is left to match.
- A common value with common words, such as status `200` in a web app, gives little: the
  stale tests did not even write the number, and hundreds of others did.
