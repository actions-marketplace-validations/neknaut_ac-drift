# GitHub Action

`neknaut/ac-drift` runs the same analysis in a workflow. It needs Python 3.10+, which
GitHub-hosted runners already have.

## When someone edits the criteria in an issue

```yaml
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

The current text is compared with every earlier version of the issue, not only the one before
the edit. A test that still checks a value from three edits ago stays in the report until it is
fixed; those entries are marked "in an earlier edit". If the edit history cannot be read, the
action warns and compares with the previous version only.

Only the "Acceptance criteria" section is compared (see `section`). If it changed, the
action posts one comment on the issue listing the tests that may now be wrong, and updates
that same comment on later edits. Title edits and edits outside the section do nothing.

Issues without that section (bug reports, questions) are skipped, so the workflow is safe to
install on a busy repository. If the section is added or removed in an edit, the missing
side counts as empty. Set `require-section: false` to compare whole issue bodies instead.

The tests are read from the checked-out default branch.

## When criteria files change in a pull request

```yaml
on: pull_request
jobs:
  ac-drift:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0   # the old version comes from the PR base
      - uses: neknaut/ac-drift@v0
        with:
          ac-files: docs/stories/checkout.md docs/stories/refunds.md
          fail-on: high
          comment: true    # needs `pull-requests: write`
```

## Inputs

| Input | Default | |
|---|---|---|
| `ac-files` | | files tracked in git, separated by spaces or newlines |
| `base` | PR base, then `HEAD~1` | git ref with the old version of `ac-files` |
| `old`, `new` | | two files to compare, instead of `ac-files` |
| `section` | auto | heading to read; auto uses an "Acceptance criteria" heading when present |
| `require-section` | `auto` | skip documents without that heading: `true`, `false`, or `auto` (required for issue edits only) |
| `repo` | `.` | folder to scan for tests |
| `min-confidence` | `medium` | hide weaker findings (lowered to `fail-on` if that is weaker) |
| `fail-on` | `never` | fail the step at this confidence or above |
| `comment` | `auto` | `true`, `false`, or `auto` (comment on issue edits only) |
| `github-token` | `github.token` | token used to comment |

When several sources are possible, the order is `old`/`new`, then an `issues` event,
then `ac-files`.

## Outputs

| Output | |
|---|---|
| `findings` | tests flagged at or above `min-confidence` |
| `high` | high-confidence findings |
| `untested` | new values or strings no test uses yet |

The Markdown report is always written to the job summary. Each finding links to the line of the
test in the scanned commit. In a comment, a very long report is
shortened to fit GitHub's limit, and @mentions in the criteria do not notify anyone.

```yaml
      - id: drift
        uses: neknaut/ac-drift@v0
        with:
          ac-files: docs/checkout.md
      - if: steps.drift.outputs.high != '0'
        run: echo "Review the tests listed in the job summary"
```
