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
  may use (`30%` → `30`, `0.3`; `30 minutes` → `30`, `1800`, `1800000`; `500k` → `500000`);
- **strings**: quoted text that is gone;
- **words**: keywords that are gone from the whole new document (a word that moved to
  another criterion is not "removed").

When the same number of values were removed and added, they are paired in order, which is
how a finding can suggest `500_000 → 300_000`.

## 2. Tests

Test files are found by name (`test_*.py`, `*_test.go`, `*.test.ts`, `*Test.java`,
`*_spec.rb`, `*.feature` …) or by folder (`tests/`, `spec/`, `__tests__/` …).
`--include` and `--exclude` override this.

Each file is split into individual tests: Python `def test_*` (with decorators such as
`@pytest.mark.parametrize`), JavaScript `it`/`test`, Go `func Test*`, methods annotated
with `@Test`, `[Fact]`, `#[test]` and similar, RSpec `it … do`, and Gherkin scenarios.
Lines outside any test form one extra unit, "(module level)", for shared constants and
fixtures.

For every line it extracts numeric literals (`500_000`, `5e5`, `500L`), string literals,
and numbers written inside strings (`'Free shipping over 500k'`). A line is *strong* when
it is an assertion (`assert`, `expect`, `toBe`, `assertEquals`, `t.Errorf` …) or test data
(decorators, annotations, Gherkin `Then` steps and tables).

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

Values under 10 and values that still appear elsewhere in the new criteria count half.
Literal evidence is capped at 8. A test with only word evidence needs at least two shared
words to be considered at all.

Totals map to confidence: **high** 6+, **medium** 4–5, **low** 2–3. Then three caps apply:

- a test that shares **no** words with the criterion is at most **low**: a matching `30`
  in a chess clock test is not about a session timeout;
- a test that shares **one** word, and has no removed word in its name, is at most
  **medium**;
- the "(module level)" and "(whole file)" units are at most **medium**.

The default `--min-confidence medium` hides low findings.

## 4. Untested values

For changed and added criteria, any new value or string that appears in no test at all is
listed as *untested*: the behaviour changed, and nothing checks the new version yet.

## What it cannot see

- Values computed at run time (`THRESHOLD - 1`) unless the constant sits in a test file.
- Expectations in snapshot files, fixtures in other formats, or mocks built elsewhere.
- A rewrite that shares no numbers, strings or distinctive words with the tests.

The [Claude Code skill](../skills/ac-drift/SKILL.md) covers these by having an agent read
each flagged test and search for the rest.
