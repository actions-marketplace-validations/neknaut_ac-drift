---
name: ac-drift
description: Use when acceptance criteria, a user story or a spec changed and the tests may still check the old behaviour. Finds tests that assert the old criteria, confirms each one, and proposes the updated assertion.
---

# ac-drift

When a product owner edits an acceptance criterion, the code and its tests often keep
following the old wording, and everything stays green. This skill finds those tests.

## 1. Get the old and new criteria

- AC file in git: old = the base branch version, new = the working tree. This includes spec
  files such as Spec Kit's `specs/*/spec.md`, Kiro's `.kiro/specs/*/requirements.md` and
  OpenSpec's `openspec/specs/*/spec.md`.
- AC in a GitHub issue or PR: use `--issue owner/repo#N`; it compares the body with
  every earlier version (`--issue-old previous`, `first` or a date for just one).
- AC pasted in chat or in another tracker: write both versions to temporary `.md` files,
  one criterion per bullet. Keep IDs such as `AC1:` if they exist.

## 2. Run the scanner

```bash
sh "${CLAUDE_SKILL_DIR}/scripts/ac-drift" OLD.md NEW.md --repo <project> --format json --min-confidence low
sh "${CLAUDE_SKILL_DIR}/scripts/ac-drift" --ac docs/story.md --base origin/main --repo . --format json --min-confidence low
sh "${CLAUDE_SKILL_DIR}/scripts/ac-drift" --issue owner/repo#42 --repo . --format json --min-confidence low
```

The script runs the scanner that ships with the plugin (Python 3.10+, nothing to install).
If the skill was copied on its own, it uses an installed `ac-drift` instead
(`pip install git+https://github.com/neknaut/ac-drift`).

The JSON lists each changed criterion with `findings` (test, file, line, matching
evidence, suggested replacement) and `untested` (new values no test uses yet).
The scanner only matches literals and words; it does not understand the code.

## 3. Confirm every finding

For each finding, open the test and decide. When one change matches very many tests, those
with `"tied": false` share only the value with the criterion: judge the others first, then go
through these by file and test name, because a stale test can be among them.

- **Stale**: the test asserts the old behaviour. Propose the edit. Use the
  `suggest` field as a starting point, but check that it really is the expected value
  (fees, rounding and boundaries often need more than a find-and-replace).
- **Still valid**: the value or word is used for an unrelated reason. Say why in one line.
  If the test checks the old rule on purpose (legacy data, a migration), suggest an
  `# ac-drift: ignore` comment on its first line so it is not reported again.
- **Unsure**: say what you would need to know.

Then look for stale tests the scanner cannot see: values computed from a constant,
fixtures, snapshots, mocks and helpers. Search for the names of constants that hold the
old value (for example `FREE_SHIPPING_FROM = 50` in the code under test).

## 4. Report

Group by criterion. For each one: the change in one line, stale tests with the proposed
edit, tests kept and why, and new behaviour that has no test yet (from `untested`).
To check new or agent-written tests against a whole spec, `--coverage SPEC.md` (with the
same script) lists each criterion as tested, values not tested, or without a test; open the
named tests before you trust a "tested".
Do not edit files unless the user asked for fixes. If they did, change the tests and the
code under test together, run the test suite, and report what passed and what failed.
