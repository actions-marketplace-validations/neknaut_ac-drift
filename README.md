# ac-drift

[![PyPI](https://img.shields.io/pypi/v/ac-drift)](https://pypi.org/project/ac-drift/)
[![CI](https://github.com/neknaut/ac-drift/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/neknaut/ac-drift/actions/workflows/ci.yml)
[![GitHub Marketplace](https://img.shields.io/badge/GitHub%20Marketplace-Acceptance%20Criteria%20Drift-orange?logo=github)](https://github.com/marketplace/actions/acceptance-criteria-drift)

**The PO changed one sentence. 40 tests are still green. 3 of them are checking the wrong thing.**

`ac-drift` compares two versions of your acceptance criteria and points at the tests that
still assert the old behaviour, with the line, the evidence and the value it should become.
No tags, no traceability matrix, no setup: give it the old AC, the new AC and your repo.

<p align="center"><img src="https://raw.githubusercontent.com/neknaut/ac-drift/main/docs/demo.svg" alt="ac-drift comparing two versions of a user story and flagging the tests that still assert the old one" width="820"></p>

<details>
<summary>The same output as text</summary>

```console
$ ac-drift ac/v1.md ac/v2.md --repo .
ac-drift: 3 changed, 1 added · 4 tests to review (2 high, 2 medium) · scanned 1 file, 5 tests

AC1  changed
  - Orders from $50 get free shipping.
  + Orders from $35 get free shipping.
  diff: 50 → 35
  HIGH    tests/test_shipping.py:9  test_free_shipping_at_threshold
             10 | assert shipping_fee(50) == 0
                | 50 → 35
  MEDIUM  tests/test_shipping.py:13  test_fee_just_below_threshold
             14 | assert shipping_fee(49) == 5
                | boundary of 50; 49 → 34
  untested: 35 (no test uses this yet)

AC3  changed
  - Guest users can check out without an account.
  + Only signed-in users can check out.
  diff: −account  −guest
  MEDIUM  tests/test_shipping.py:21  test_guest_checkout_allowed
          test name mentions removed word: guest

AC4  changed
  - The coupon code "FREESHIP" waives the fee for any order.
  + The coupon code "SHIPFREE" waives the fee for any order.
  diff: "FREESHIP" → "SHIPFREE"
  HIGH    tests/test_shipping.py:25  test_coupon_waives_fee
             26 | assert shipping_fee(20, coupon="FREESHIP") == 0
                | "FREESHIP" → "SHIPFREE"
  untested: "SHIPFREE" (no test uses this yet)

AC5  added
  + Free shipping is capped at 3 orders per day per user.
  diff: +3
  untested: 3 (no test uses this yet)

1 criterion unchanged.
```

</details>

All five tests in that example pass. That is the problem: when the code and the tests were
both written against the old criterion, nothing turns red. You can run it yourself from
[`examples/shipping`](https://github.com/neknaut/ac-drift/tree/main/examples/shipping).

## Install

Python 3.10+, no dependencies.

```bash
pipx install ac-drift
# or
pip install ac-drift
# or run it without installing, with uv
uvx ac-drift --help
```

## Use

```bash
# two files
ac-drift story-old.md story-new.md --repo .

# old version from standard input
git show main:docs/checkout.md | ac-drift - docs/checkout.md

# an AC file tracked in git: compare the base branch with your working tree
ac-drift --ac docs/stories/checkout.md --base origin/main

# a GitHub issue: compare its body with every earlier version
ac-drift --issue acme/shop#42
ac-drift --issue https://github.com/acme/shop/issues/42 --issue-old 2026-12-01

# Markdown for a PR comment, JSON for tools and agents
ac-drift --ac docs/checkout.md --base origin/main --format md
ac-drift old.md new.md --format json

# fail CI when a likely stale test is found
ac-drift --ac docs/checkout.md --base origin/main --fail-on medium

# which criteria have no test at all (for example, after an agent wrote the tests)
ac-drift --coverage docs/checkout.md
```

| Option | |
|---|---|
| `--repo DIR` | where to look for tests (default `.`) |
| `--ac FILE --base REF [--head REF]` | read the old (and optionally new) version from git |
| `--issue OWNER/REPO#N` | read a GitHub issue or PR body and its edit history (uses `GITHUB_TOKEN` or `gh`) |
| `--issue-old all\|previous\|first\|DATE` | which earlier version of the issue to compare with (default `all`) |
| `--section HEADING` | only read what is under headings with this name |
| `--format text\|md\|json` | output format |
| `--color auto\|always\|never` | colour the text report (default `auto`: in a terminal, unless `NO_COLOR` is set) |
| `--min-confidence low\|medium\|high` | hide weaker findings (default `medium`) |
| `--fail-on never\|low\|medium\|high` | exit 1 when a finding reaches this level |
| `--coverage` / `--fail-uncovered` | list the criteria of one spec and their tests; exit 1 if one has none ([details](https://github.com/neknaut/ac-drift/blob/main/docs/cli.md#coverage)) |
| `--include GLOB` / `--exclude GLOB` | override which files count as tests |
| `--glossary FILE.json` | extra word mappings, e.g. `{"subscriber": "member"}` |

### Writing criteria

Anything readable works: bullets, numbered lists, `AC1:` lines, `## AC1` headings, tables,
paragraphs, or Gherkin `Scenario:` blocks. Old and new are paired by ID and wording, so
inserting a criterion and renumbering the rest is fine. If the document has "Acceptance criteria" headings (or
"Definition of done"), only those parts are read, so the rest of an issue can change freely.

## What it catches

| The AC says | The test has | Found as |
|---|---|---|
| `$1,500`, `$1,500.00`, `$1.5k`, `1,500 USD` | `1_500`, `1500`, `1.5e3` | value |
| `$50` | `5000` (cents) | value |
| `at least eight characters`, `two weeks` | `8`, `timedelta(days=14)` | value |
| `2 years` | `730` (days) | value |
| `30%` | `0.3` | value |
| `30 minutes` | `1800` (seconds) or `1800000` (ms) | value |
| `from $1,500` | `1_499`, `1_501` | boundary |
| `over $1,000` | `Decimal("1000.01")`, `999.99` | boundary |
| `at least 8 characters` | `MIN_PASSWORD_LENGTH == 8`, `len(password) >= 8` | value |
| `"FREESHIP"` | `coupon="FREESHIP"` | string |
| `Guest users can …` (removed) | `test_guest_checkout_allowed` | word |
| `30 minutes` → `30 seconds` | `1800` → suggests `30` | value |
| `can …` → `cannot …`, `at least 18` → `over 18` | tests on the same subject | meaning |
| `$1,500` | `FREE_FROM = 1_500`, used in the test or imported from a test helper | value |
| `$50` | a row `{50, 0},` in a table-driven test | value |
| `$50` | a pytest fixture `return order(total=50)`, in the file or a `conftest.py` | value |
| `$50` | `self.cart = Cart(total=50)` in `setUp`, `beforeEach`, `@BeforeEach` or RSpec `let` | value |
| `$50` | a helper `def make_cart(total=50)` that the test calls | value |
| `$50` | `tests/fixtures/order.json`, an `it.each` or `describe.each` table, a Jest snapshot | value |
| `5 MB`, `6 pm`, `2 weeks` | `5 * 1024 * 1024`, `time(18, 0)`, `RETURN_DAYS == 14` | value |
| `Guests can check out` | `test_anonymous_purchase` | word |
| a condition added: `… on their first order` | tests of the old, wider rule | meaning |
| numbers in messages | `'Free shipping over $1.5k'` → suggests `$1k` | value |
| `$50` → `$35` | `Decimal("50.00")` → suggests `35.00` | value |

It reads tests in Python, JavaScript/TypeScript, Go, Java, Kotlin, Groovy (Spock), C#, Ruby,
Elixir, PHP, Rust (also `#[cfg(test)]` modules next to the code), C/C++ (GoogleTest, Catch2),
Swift, Scala, Dart and Gherkin `.feature` files, plus test data in `fixtures/` and `testdata/`
folders, and splits them into individual tests, so each finding points at one test, not one file.
`User(age=50)` does not count for "orders from $50": a number bound to a name that cannot hold
the criterion's amount, percentage, duration or size is left out.

### Criteria in another language

Numbers and quoted strings mean the same thing in any language, so criteria written in
another language still match the literals in your tests. To match words too, map the
terms your criteria use to the names in your code with `--glossary`
(`{"purchase order": "order", "shopper": "customer"}`).

### How confidence works

Each test gets points for literals that match the old criterion (more when they sit on an
assertion or test-data line), for removed words in its name or body, and for vocabulary it
shares with the criterion. A test that shares no words with the criterion never goes above
`low`, however many numbers match, so `30` in a chess clock test does not get flagged
because a session timeout changed from 30 to 15 minutes.

### Keeping a test that checks the old rule

Some tests check the old rule on purpose: orders placed before the change keep the old
threshold, or a migration test reads old data. Mark them with an `ac-drift: ignore` comment, so
`--fail-on` can stay on:

```python
def test_legacy_orders_keep_free_shipping():  # ac-drift: ignore - placed before the change
    assert legacy_fee(Order(total=50)) == 0
```

On the test's first line (or its decorator or annotation), or on a comment line right above
it, the marker skips the whole test. On any other line it skips that line, or the line under
a comment line: one row of a table, one constant. `ac-drift: ignore-file` skips the file. The
marker counts in comments only, and the summary says how many tests were skipped.

## GitHub Action

### Comment when someone edits the criteria in an issue

Most teams keep acceptance criteria in issues, not in the repo. With this workflow, editing
an issue's "Acceptance criteria" section gets a comment listing the tests that may now be
wrong. Edits elsewhere in the issue, and issues without that section, are ignored, and the
comment is updated, not repeated. The text is compared with every earlier version, so a test
left behind three edits ago stays listed until it is fixed.

See the comment it posted on [an example story](https://github.com/neknaut/ac-drift/issues/36).

```yaml
# .github/workflows/ac-drift.yml
on:
  issues:
    types: [edited]
permissions:
  contents: read
  issues: write
jobs:
  ac-drift:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: neknaut/ac-drift@v0
```

### Check criteria files in a pull request

```yaml
on: pull_request
jobs:
  ac-drift:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: neknaut/ac-drift@v0
        with:
          ac-files: docs/stories/checkout.md docs/stories/refunds.md
          fail-on: high
```

The report goes to the job summary (and to a PR comment with `comment: true`), and each
flagged test is marked on its line in the pull request's changed files. Outputs `findings`,
`high` and `untested` can drive later steps. If your tests are not found by name, add
`include: checks/**/*.py`; see [all inputs](https://github.com/neknaut/ac-drift/blob/main/docs/github-action.md#inputs).

## With AI coding agents

Agents write new tests for a new rule and leave the old ones green. ac-drift can put the
stale tests in front of the agent as soon as the spec changes.

**Claude Code**

```text
/plugin marketplace add neknaut/ac-drift
/plugin install ac-drift@ac-drift
```

The plugin brings the scanner with it, so there is nothing else to install (Python 3.10+).
It has a hook, which reports stale tests right after Claude edits a spec, and a skill, which
has Claude run the scanner, open every flagged test, decide whether it is really stale and
propose the fix, also where text matching cannot see, such as values computed from
constants.

The plugin works on your machine. The hook and the skill run the bundled scanner, which reads
your spec and test files and asks `git` for the earlier version; it writes no files and sends
nothing. The one exception is `--issue`, which reads that issue and its edit history from
api.github.com, using `GITHUB_TOKEN`, `GH_TOKEN` or your `gh` login.

To use only the skill, copy [`skills/ac-drift`](https://github.com/neknaut/ac-drift/tree/main/skills/ac-drift) into
`.claude/skills/` and install the scanner as above.

**[Spec Kit](https://github.com/neknaut/ac-drift/blob/main/integrations/spec-kit/README.md)**, **Codex, Cursor, Copilot** (an `AGENTS.md`
snippet) and **pre-commit**: see [Using ac-drift with AI coding agents](https://github.com/neknaut/ac-drift/blob/main/docs/agents.md).

## Documentation

- [Writing criteria ac-drift can follow](https://github.com/neknaut/ac-drift/blob/main/docs/writing-criteria.md)
- [How it works](https://github.com/neknaut/ac-drift/blob/main/docs/how-it-works.md), including how confidence is scored
- [Command line reference](https://github.com/neknaut/ac-drift/blob/main/docs/cli.md)
- [GitHub Action reference](https://github.com/neknaut/ac-drift/blob/main/docs/github-action.md)
- [AI coding agents, Spec Kit and pre-commit](https://github.com/neknaut/ac-drift/blob/main/docs/agents.md)

## Limits

- It matches literals and words. It does not run or understand your code. Constants, pytest
  fixtures, setup code and helper functions are followed within test files, not through values
  computed at run time or by product code.
- Common synonyms are built in (guest = anonymous, checkout = purchase, cart = basket …). If
  your code uses its own words, map them with `--glossary`, or let the skill look for them.
- A rewrite with no numbers, strings or distinctive words in common gives little to match.
- A common value in a large suite, such as status `200`, matches hundreds of tests. When one
  change matches more than 20, the report shows in full those that something besides the value
  ties to it, and lists the rest by file and line.
- Small numbers (`1`, `3`) appear everywhere, so they count for less, unless they are set to or
  compared with a name that uses the criterion's words (`MIN_PASSWORD_LENGTH == 8`).
- Findings are leads, not verdicts. Read them, or let the skill do it.

## Development

```bash
python -m unittest discover -s tests -t .
python -m ac_drift examples/shipping/ac/v1.md examples/shipping/ac/v2.md --repo examples/shipping
python benchmark/run.py    # labelled cases: what is found, missed and wrongly reported
python docs/make_demo.py   # regenerate docs/demo.svg after changing the report or its colours
```

Issues and pull requests are welcome, especially test-framework layouts it splits badly and
glossaries for other languages.

## License

[MIT](https://github.com/neknaut/ac-drift/blob/main/LICENSE)
