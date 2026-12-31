# Using ac-drift with AI coding agents

When a spec changes, an agent writes the new behaviour and its new tests, while old tests
keep passing against the old rule. These setups put the list of stale tests in front of the
agent (or you) at the moment the spec changes.

## Claude Code

```text
/plugin marketplace add neknaut/ac-drift
/plugin install ac-drift@ac-drift
```

The plugin brings the scanner (Python 3.10+, nothing else to install) and:

- **A hook.** After Claude edits a spec file, it is told which tests still assert the old
  criteria, without being asked. A spec file is a Markdown file under `specs/`, `stories/`,
  `requirements/`, `acceptance/`, `ac/`, `openspec/` or `.kiro/`, one named `spec.md`,
  `requirements.md` or `story.md`, or any Markdown file with an "Acceptance criteria"
  heading. It is compared with the last commit; new files and unchanged criteria are
  silent. Set `AC_DRIFT_HOOK=off` to switch it off.
- **A skill.** "Check the tests against this spec change" runs the scanner, opens every
  flagged test, decides whether it is really stale and proposes the fix.

On Windows the hook and the skill need Git Bash, which comes with Git for Windows.

## Spec Kit

```bash
git clone https://github.com/neknaut/ac-drift /tmp/ac-drift
specify extension add --dev /tmp/ac-drift/integrations/spec-kit
```

It adds `/speckit.ac-drift.check` and runs it after `/speckit.specify`, `/speckit.clarify`
and `/speckit.implement`. See [its README](../integrations/spec-kit/README.md).

## Codex, Cursor, Copilot and other agents

Add this to the project's `AGENTS.md`:

```markdown
## Specs and tests

After changing a spec, story or acceptance criteria, run
`uvx --from git+https://github.com/neknaut/ac-drift@v0 ac-drift --ac <spec file> --repo .`
before you finish (add `--base origin/main` if the change is already committed). It lists
tests that still assert the old criteria. Update each one to the new rule, or say why it
should stay (a comment with `ac-drift: ignore` keeps it quiet). Do not weaken a test or
change the spec only to make them agree.
```

`uvx` comes with [uv](https://docs.astral.sh/uv/). With ac-drift installed
(`pipx install git+https://github.com/neknaut/ac-drift`), the command is just `ac-drift`.

## pre-commit

With [pre-commit](https://pre-commit.com), a commit that changes a spec is stopped while
tests still assert the old criteria, whoever or whatever wrote it:

```yaml
repos:
  - repo: https://github.com/neknaut/ac-drift
    rev: v0.7.1
    hooks:
      - id: ac-drift
```

It stops on high-confidence findings. `args: [--fail-on, medium]` is stricter;
`args: [--fail-on, never]` with `verbose: true` only reports. `SKIP=ac-drift git commit`
skips it once.

## Pull requests

The [GitHub Action](github-action.md) comments on a pull request or an issue with the same
report, whether a person or an agent made the change.
