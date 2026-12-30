# Contributing

Thanks for helping. ac-drift is small on purpose: plain Python, no dependencies, and
every behaviour backed by a test.

## The most useful contributions

1. **A missed or wrong finding.** If ac-drift flagged a test that has nothing to do with
   the change, or missed one that was stale, open a
   [missed or wrong finding](https://github.com/neknaut/ac-drift/issues/new?template=finding.yml)
   issue with the old criterion, the new one and the test. These cases go into
   `benchmark/cases.py`.
2. **A test layout it splits badly.** A framework or style where one finding covers
   several tests, or the whole file.
3. **Glossary entries for your language.** Words in acceptance criteria mapped to the
   names used in code (see `GLOSSARY` in `ac_drift/text.py`).

## Set up

```bash
git clone https://github.com/neknaut/ac-drift
cd ac-drift
python -m unittest discover -s tests -t .
```

Python 3.10 or newer. Nothing to install.

## Making a change

- Add a test that fails before your change. Scenario tests in `tests/test_analyze.py`
  build a small repository in a temporary folder; copy one of those.
- Run `python benchmark/run.py`. If the list of mistakes changes, update `KNOWN` in
  `tests/test_benchmark.py` and say why in the pull request.
- Keep findings explainable: every point a test gets should show up as a hit in the report.
- If you change the report format or its colours (`STYLES` in `ac_drift/report.py`),
  regenerate the demo with `python docs/make_demo.py`. It draws the real `--color always`
  output, and CI checks that `docs/demo.svg` is current.
- Run the demo once: `python -m ac_drift examples/shipping/ac/v1.md examples/shipping/ac/v2.md --repo examples/shipping`.

## Where things are

| File | What it does |
|---|---|
| `ac_drift/criteria.py` | splits a document into criteria and pairs old with new |
| `ac_drift/text.py` | numbers, units, quoted strings, keywords, glossary |
| `ac_drift/scan.py` | finds test files and splits them into individual tests |
| `ac_drift/analyze.py` | scores each test against each changed criterion |
| `ac_drift/report.py` | text, Markdown and JSON output |
| `ac_drift/github.py` | GitHub issues, edit history and comments |
| `ac_drift/action.py` | the GitHub Action entry point |
| `benchmark/` | labelled cases and the script that measures them |

## Pull requests

One topic per pull request, with a short description of the problem and how you tested
the fix. By contributing you agree that your work is released under the MIT license.
