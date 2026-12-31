---
description: "List the tests that still assert acceptance criteria that have changed"
---

## User Input

```text
$ARGUMENTS
```

Consider the user input before proceeding (if it is not empty): it may name the spec, the
test folder, or the commit to compare with.

## Goal

A test written for an earlier version of a spec keeps passing while asserting the old rule.
Find those tests. This command reports; it does not change files.

## Steps

1. Pick the spec file: the one the user named, otherwise the current feature's `spec.md`
   under `specs/`, plus any other spec this work has edited
   (`git status --porcelain -- '*.md'`).

2. Compare it with its earlier version, from the project root:

   ```bash
   ac-drift --ac specs/<feature>/spec.md --repo . --format json
   ```

   This compares with the last commit. If the change to the spec is already committed, add
   `--base <commit or branch from before the change>`, for example `--base origin/main`.

   If `ac-drift` is not installed, run it with
   `uvx --from git+https://github.com/neknaut/ac-drift@v0 ac-drift` in its place (same
   arguments). If neither works, say that the check was skipped and how to install it
   (`pip install git+https://github.com/neknaut/ac-drift`), and carry on.

3. A spec that is new has nothing to compare with: say so in one line and stop.

4. Open each test in the findings and decide: **stale** (it asserts the old rule), **still
   valid** (the value means something else there), or **unsure** (ask). Then report:

   | Test | Criterion (was → now) | Verdict |
   |---|---|---|

   Also list the `untested` values: rules of the new spec that no test checks.

5. If updating tests is part of the current task, update the stale ones to the new rule.
   Never weaken a test or change the spec only to make them agree. A test that keeps an old
   value on purpose gets a comment with `ac-drift: ignore`.
