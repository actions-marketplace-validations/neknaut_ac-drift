# Command line

```text
ac-drift OLD NEW [options]
ac-drift --ac FILE [--base REF] [--head REF] [options]
ac-drift --issue OWNER/REPO#N [--issue-old WHICH] [options]
ac-drift --coverage SPEC [options]
```

## Where the criteria come from

| Option | |
|---|---|
| `OLD NEW` | two files; either one can be `-` to read standard input (`git show main:docs/checkout.md \| ac-drift - docs/checkout.md`) |
| `--ac FILE` | a file tracked in git; the old version comes from `--base` (default `HEAD`), the new one from the working tree or `--head REF` |
| `--issue REF` | a GitHub issue or pull request (`owner/repo#42`, or the URL from the browser) and its edit history |
| `--issue-old WHICH` | `all` (default: every earlier version), `previous` (the version before the last edit), `first`, or a date such as `2026-12-01` |
| `--section HEADING` | read only what is under headings with this name (those that start with it when none says just that); by default the "Acceptance criteria" sections are read when both versions have one |

`--issue` needs a token: `GITHUB_TOKEN` or `GH_TOKEN`, or a signed-in GitHub CLI
(`gh auth login`). For GitHub Enterprise set `GITHUB_API_URL`.

A file that did not exist at `--base` counts as empty, so every criterion is *added*. A file that
is in neither version is an error.

## What to scan

| Option | |
|---|---|
| `--repo DIR`, `-C DIR` | where to look for tests (default `.`); a single file also works |
| `--include GLOB` | treat matching files as tests, instead of the built-in detection (repeatable) |
| `--exclude GLOB` | skip matching files (repeatable) |

Folders such as `node_modules`, `venv`, `dist`, `build`, `target`, `vendor` and hidden
folders are always skipped.

A comment `ac-drift: ignore` on a test's first line, or on a comment line right above it, skips
that test; on another line it skips that line (or the line under a comment line).
`ac-drift: ignore-file` skips the whole file. Skipped tests are counted in the summary
("scanned 12 files, 140 tests (2 ignored)") and in the JSON as `ignored_tests`.

## Coverage

`--coverage` asks a different question, of one version of a spec: which criteria have a
test? It needs no earlier version, so it checks tests you (or an agent) have just written.

```bash
ac-drift --coverage docs/checkout.md --repo .
ac-drift --coverage --ac specs/login/spec.md --head HEAD     # the committed version
```

A criterion is **tested** when a test names its ID (`AC1`, `ac_1`, also in a comment above
the test or the title of a `describe` block around it), or asserts one of its values and
shares its words, or, for a rule without values, is named after it. It is **values not
tested** when tests are about it but none uses its values, and **no test** otherwise. Each
line says which test and why. Story titles, headers and rationale in a spec that lists its
rules are skipped, as are "Key entities", "Assumptions" and "Out of scope" sections.

Like the drift report, this reads text: it can miss a test that states a rule in other words,
and a test that shares a value and a word with a criterion may be about something else.

| Option | |
|---|---|
| `--coverage` | list the criteria of one spec (`SPEC`, `--ac FILE` or `--issue REF`) and their tests |
| `--fail-uncovered` | exit 1 when a criterion is not tested |

`--section`, `--repo`, `--include`, `--exclude`, `--glossary` and `--format` work as below.

## Glossary

`--glossary FILE.json` adds word mappings on top of the built-in synonyms. Keys
are phrases as they appear in your criteria (case and accents are ignored), values are the words
your code uses, as one string each:

```json
{
  "subscriber": "member membership",
  "delivery charge": "shipping fee",
  "inventory": "warehouse stock"
}
```

## Output

| Option | |
|---|---|
| `--format text` | for the terminal (default) |
| `--format md` | Markdown, for PR comments and job summaries |
| `--format json` | for scripts and agents |
| `--color auto\|always\|never` | colour the text report: levels, old and new criteria, suggested values (default `auto`) |
| `--min-confidence low\|medium\|high` | hide weaker findings (default `medium`; lowered to `--fail-on` if that is weaker) |

With `--color auto` the text report is coloured only when it goes straight to a terminal: not
when it is piped or written to a file, not when `NO_COLOR` is set to anything, and not when
`TERM=dumb`. `FORCE_COLOR` turns colour on anyway, for CI logs that show it. `--color always`
and `--color never` override all of these. Markdown and JSON are never coloured.

When more than 20 tests match one change, the text and Markdown reports show in full the ones
that something besides the value links to the criterion, and list the rest as file and line
([how they are told apart](how-it-works.md#3-scoring)).

The JSON has a `summary` (counts) and a `criteria` list. Each criterion has `id`, `was` (the ID
before renumbering, or null), `status`, `earlier`, `old`, `new`, `removed`, `added`, `meaning`, `untested` and `findings`; each finding has
`path`, `test`, `line`, `end`, `score`, `confidence`, `tied` (false when only the value links it
to a criterion that many tests match), `context` (shared words) and `hits`
(`line`, `kind`, `code`, `matches`, `suggest`).

## Hooks

`ac-drift --hook claude-code` reads a Claude Code `PostToolUse` event from standard input
and, when the edited spec file has stale tests, answers with a note for the agent. It always
exits 0. `ac-drift --hook pre-commit FILE...` checks each file against its last commit and
exits 1 on a finding at `--fail-on` (default `high`) or above. Both are set up for you by the
[plugin and pre-commit configurations](agents.md).

## Exit codes

| Code | |
|---|---|
| 0 | done (findings do not change this unless `--fail-on` is set) |
| 1 | a finding at or above `--fail-on`, or with `--fail-uncovered` a criterion without a test |
| 2 | usage error, missing file, or GitHub/git failure |
