# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## [0.7.1] - 2026-12-31

### Added

- A plugin icon, and the one host the plugin reaches (`api.github.com`, for criteria kept in
  issues) declared in `plugin.json`.

### Fixed

- When more than 20 tests matched one change, 0.7.0 lowered those it could not tie to the
  criterion to low confidence, which hid them. A stale test need not share more than the
  value: for FastAPI's change from status 403 to 401 it hid 10 of the 20. Nothing is hidden
  now. Tied tests are shown in full and first, the others are listed as file and line, and
  they keep their confidence, so `--fail-on` counts them again.

### Changed

- The words that name a value ("status code 403", "870,000 iterations") no longer tie a test
  to a criterion, so fewer tests are shown in full.
- Each finding in the JSON has `tied`; `demoted` is gone.
- ac-drift is on PyPI: `pip install ac-drift` or `uvx ac-drift`. The README's links and image
  work there.
- Reading a large test suite takes about a third of the time: Django's 16,000 tests went from
  31 to 10 seconds in one measurement, with the same results.

## [0.7.0] - 2026-12-31

### Added

- `--coverage` lists which criteria of a spec have a test: tested, values not tested, or no
  test, each with the tests and why. `--fail-uncovered` exits 1 when one is not tested.
- The Claude Code plugin checks a spec as soon as the agent edits it and tells it which tests
  are stale (`AC_DRIFT_HOOK=off` turns this off). The plugin runs its own copy of ac-drift, so
  nothing else has to be installed; it needs Python 3.10 or newer.
- A Spec Kit extension (`ac-drift-spec-kit.zip` on the release), a pre-commit hook and, in
  [docs/agents.md](https://github.com/neknaut/ac-drift/blob/main/docs/agents.md), a setup for agents that read `AGENTS.md`.
- `python benchmark/releases.py` measures ac-drift on behaviour changes between releases of
  Django, Werkzeug and Click; the results are in [how-it-works](https://github.com/neknaut/ac-drift/blob/main/docs/how-it-works.md#on-real-releases).

### Changed

- When a common value (exit code `0`, `"http"`) would report more than 20 tests for one
  change, those that nothing else ties to the criterion are lowered to low confidence. The
  report says how many, and the JSON has `demoted`.
- The GitHub Action's `include` input adds files to the built-in test detection, as its
  documentation says. Before, it replaced the detection. `--include` on the command line still
  replaces it.
- A renumbered criterion is named by its new ID, with the old one beside it ("AC4 (was AC3)"),
  and the JSON has `was`. Before, the report could show two sections called "AC3".
- The summary and the Action's `findings` and `high` outputs count tests: a test flagged for two
  criteria is one.

### Fixed

- A file with several "Acceptance criteria" sections (one per story, or a Kiro spec) was read
  only up to the end of the first, so changes in the others were missed.
- Line numbers of criteria under such a heading were counted from the heading, not from the
  top of the file.
- `FR-001` and `NFR-1` were not read as criterion IDs, as Spec Kit writes them.
- A `repo` folder or a file in `ac-files` that did not exist passed silently, so `fail-on` never
  stopped anything, and so did `--ac` with a misspelled file and `--head`. It is an error now
  (a warning when other listed files exist).
- A criteria file that was new since the base was compared as a whole document, not by its
  "Acceptance criteria" section.
- `**AC2:** …` lines were merged into the criterion above them.
- A document that starts with a horizontal rule lost the criteria up to the next one.
- "30 percent" and Vietnamese "12 tháng" and "5 năm" are read as a percentage and a time span,
  "chi tiết" is no longer a negation, and a glossary phrase inside a longer one no longer adds
  its own words.
- A new value written like `1.5k` is suggested as `1k`, not `1.0k`.
- Rust typed literals (`50u32`, `5_000_i64`) were not read.
- Values in one-line `/* */` comments, quoted text in trailing comments, and numbers in Gherkin
  comments and tags were reported.
- `ab_testing.py`, `user_testimonials.ts` and `cart.spectrum.ts` were scanned as tests, while
  Django's `tests.py`, Rust's `tests.rs` and Cypress `*.cy.tsx` files were not found.
- A Rust file added with `--include` was skipped unless it had a `#[cfg(test)]` module.
- A backticked Kotlin name with a bracket in it crashed the run or swallowed the tests after it.
- A comment between a decorator and its `def` detached the decorator, `@CsvSource({"49,5"})`
  was read as 49.5, and `ac-drift: ignore` above a Gherkin scenario's tags did nothing.
- A glossary with a value that is not text ended in a traceback.
- `--issue` refused URLs ending in `#issuecomment-…`, `?…` or `/files`.
- Markdown from the command line showed a `__tests__` folder in bold.

## [0.6.0] - 2026-12-30

### Added

- `ac-drift: ignore` comments: on a test's first line, its decorator or annotation, or a comment
  line above it, the test is skipped; on another line that line is (one table row, one
  constant). `ac-drift: ignore-file` skips a file. The summary counts skipped tests
  ("2 tests (1 ignored)"), and the JSON has `summary.ignored_tests`.
- The GitHub Action marks each flagged test on its line (`::warning`, `::notice` for low
  findings), so it shows in the pull request's changed files. Turn it off with
  `annotations: false`.
- Action inputs `include`, `exclude` and `glossary`, as on the command line.
- Jest/Vitest `describe.each` tables (arrays and templates): the rows count at every test inside.
- A small number set to or compared with a name from the criterion counts in full:
  `MIN_PASSWORD_LENGTH == 8` for "at least 8 characters" is a medium finding, not a hidden low.
- An amount of money has boundary values one cent away: `Decimal("1000.01")` and `999.99` for
  "orders over $1,000".
- Setup code is followed: a value set in `setUp`/`setup_method`, Jest/Mocha `beforeEach`,
  JUnit `@BeforeEach`, NUnit `[SetUp]`, RSpec `before` or `let` (also `let(:cart) { Cart.new(total: 50) }`)
  counts at the tests that use that variable, together with later setup lines such as
  `self.cart.add(Item(price=50))`.
- Helper functions are followed: the values in `def make_cart(total=50)`, a JavaScript
  function or arrow function, a Java/C#/Dart method or a Go `func` outside the tests count at
  the tests that call it, also when the helper is imported from another test file.
- Jest/Vitest `it.each` template tables are one test, with their rows as test data.
- More test files: Elixir `*_test.exs`, Groovy/Spock, C/C++ with GoogleTest and Catch2,
  `.mts`/`.cts`, and Rust `#[cfg(test)]` modules inside source files.
- Test data files: JSON, YAML, CSV, TSV and TOML in `fixtures/`, `testdata/` or `cases/`
  folders, and Jest snapshots, each reported as "(data) file".
- Sizes (`5 MB` = `5_242_880`, `5_000_000` or `5120` KB), times of day (`6 pm` = `time(18, 0)`)
  and products of literals in code (`30 * 60`, `5 * 1024 * 1024`, kept in that form when
  suggesting a new value).
- A unit in a name is evidence: `RETURN_DAYS == 14` for "2 weeks" is found, `TTL_SECONDS == 30`
  for "30 minutes" is not.
- A warning when no test file was found, instead of "no test seems to assert the old wording".
- In a shallow clone (the default of `actions/checkout`) the old version's commit is fetched
  when it is missing, so `fetch-depth: 0` is no longer needed.
- pytest fixtures are followed: a value in a `@pytest.fixture` (its body or `params=[…]`)
  counts at the tests that take the fixture, in the same file or below its `conftest.py`.
  `conftest.py` files are scanned wherever they are.
- `-` reads the old or new criteria from standard input:
  `git show main:docs/checkout.md | ac-drift - docs/checkout.md`.
- The text report is coloured in a terminal: HIGH in red, MEDIUM in yellow, the old criterion
  in red and the new one in green, suggested values in green, untested values in yellow.
  `--color auto|always|never` (default `auto`) controls it; `auto` colours only a terminal and
  follows `NO_COLOR`, `FORCE_COLOR` and `TERM=dumb`. On Windows the console is switched to ANSI
  mode first. Plain, Markdown and JSON output are unchanged.
- `docs/demo.svg` is drawn from the real coloured output, so the picture in the README shows
  what the terminal shows.

### Changed

- More stale tests are found at the default confidence (setup code, helpers, fixtures, tables,
  units). A workflow with `fail-on` may now flag tests it passed before; mark the ones that
  check the old rule on purpose with `ac-drift: ignore`.
- The GitHub Action writes annotations by default (see Added); set `annotations: false` to keep
  only the job summary and the comment.
- A repository with thousands of test files is scanned several times faster: files that import
  from another test file were found by joining every file's text again for each helper file.
  3,000 files with 36,000 tests took 47 s, now 7 s.

### Fixed

- `1_000.01` keeps its underscore in suggestions: `2_000.01`, not `2000.01`.
- `find_order(order_id=3)` is no longer a medium finding for "orders ship within 3 days": the
  last word of a name says what it holds, and an id is not a number of days.
- In a shallow clone without the base commit, every criterion was reported as "added" and no
  test was flagged: git reports a missing commit like a missing file. Now the commit is fetched,
  or the run stops with an error that says so.
- A number bound to a name that cannot hold the criterion's value (`User(age=50)` for "orders
  from $50", `timeout=50`, `pageSize: 50`) is no longer reported.
- A unit that changes with its number ("2 weeks" → "30 days") is no longer listed as a removed word.
- A time such as `23:50` in a test string is read as a time of day, not as the numbers 23 and
  50: "orders from $50" no longer flags a test of an RSS date.
- Rows of a table-driven test (`{50, 0},` in Go, `(50, 0),` in Python, `[50, 0],` in
  JavaScript) count as test data. Before, a Go table test that still listed the old value
  was only a low finding and hidden by default.
- A test whose `true`/`false` assertion already follows the new limit is not reported. With
  "at least 10 characters" changed to "at least 11", `valid('a'.repeat(10))` being `false` is
  the new rule's boundary test, not a stale one. This was the benchmark's only wrong report.
- Numbers written without grouping keep it in reports: a year is `2026`, not `2,026`.

## [0.5.0] - 2026-12-28

### Added

- Dollar, euro and pound amounts also match their value in cents: `$50` finds `5000`.
- Numbers written as words, up to ninety-nine: "at least eight characters", "two weeks",
  "twenty-five dollars". "One" as a pronoun ("no one", "one of") is not a number.
- Months and years as units, and long times in shorter units: "2 weeks" finds `days=14`,
  "2 years" finds `730`.

### Fixed

- A suggested price keeps its decimals: `Decimal("50.00")` becomes `35.00`, not `35.0`.
- A release published on github.com gets its files and moves the `v0` tag. Before, the
  release workflow stopped because the release already existed, so `uses: neknaut/ac-drift@v0`
  stayed on 0.4.1.

## [0.4.2] - 2026-12-28

### Changed

- The README, the docs and the `examples/shipping` demo use US dollar amounts (`$50`,
  `$1,500.00`, `$1.5k`, `1,500 USD`) and English only. The Vietnamese example criteria are
  removed from the demo; Vietnamese criteria still work as before.

## [0.4.1] - 2026-12-27

### Changed

- The Action's report links each finding to the line of the test, with the path from the top of
  the repository. Before, the path started at the scanned folder.

## [0.4.0] - 2026-12-27

### Added

- Constants are followed from a test to their value, in the same file or in a test helper it
  imports. The report points at the test that uses the constant.
- Built-in English synonyms, such as guest/anonymous/visitor, checkout/purchase,
  sign in/log in and cart/basket.

### Changed

- A condition added to a rule is now a medium finding for tests whose name states nearly the
  whole old rule and that do not mention the condition. Purely polished sentences are ignored.

### Fixed

- Earlier edits of an issue are listed only when a test still checks the old version. Before,
  an issue with a long history filled the report with untested values.

## [0.3.0] - 2026-12-27

### Changed

- Issue edits are compared with every earlier version of the issue, not only the previous one.
  Before, a second small edit replaced the comment and lost the tests found by the first.
  `--issue-old` accepts `all` and defaults to it.
- `--fail-on` (and `fail-on`) below the minimum confidence now lowers the minimum; before, it
  had no effect.
- The headline counts each test once.
- Several old values on one line are reported together, each with its replacement.
- A test that already contains the new value is flagged with less confidence.

### Added

- Rules that change without losing a value: a negation ("can" → "cannot"), a comparison
  ("at least 18" → "over 18") or, as a low-confidence hint, a new condition. The JSON has
  them as `meaning`.

- A labelled benchmark (`python benchmark/run.py`) that CI runs on every change.

### Fixed

- Tests are split correctly when the annotation is on the same line (`@Test fun x()`), in
  Dart, ScalaTest, Pest and Kotest call style, in Playwright `test.describe` blocks, with the
  title on its own line, and around multi-line strings and comments.
- `checkout(...)` and JavaScript `require(...)` no longer count as assertions.
- "✅ Acceptance Criteria", "3. Acceptance criteria", "User acceptance criteria",
  "Acceptance criteria:" and HTML headings are recognised; "Acceptance testing notes" is not.
- A version with the criteria heading is no longer compared with the whole text of one without.
- Reports longer than GitHub's comment limit are shortened instead of rejected.
- @mentions and HTML in criteria are neutralised in Markdown reports.
- Text such as `0.001.235` or `1e999` in a test file no longer crashes the scan.
- "30 minutes" → "30 seconds" and swapped values ("10 to 30" → "30 to 10") are noticed;
  "60 minutes" → "1 hour" is not a change. Suggestions convert between units.
- After "18" → "19", a test that checks 19 is no longer reported as a boundary of 18.
- Quoted text matches whole words ("OK" is not in "token"), and a change of case counts.
- `$1,500.50` and `1.500,50` are read correctly, and "100 m" is not 100 million.
- Paragraphs, table rows and headings with numbers are read as criteria even when the
  document also has bullets. Before, they were skipped and changes to them went unnoticed.
- Inserting a criterion and renumbering the rest no longer reports them all as changed.
- "US 100 customers" is not read as an ID, and `AC1.1` is not the same ID as `AC11`.
- HTML comments in issue templates are ignored.
- UTF-16 files, as written by `>` in Windows PowerShell 5.1, can be read; other encodings give
  an error message instead of a traceback.
- Only comments by a bot or by people of the repository are updated, not any comment holding
  the ac-drift marker.
- A pull request comment is refreshed when the criteria change is reverted.
- A misspelled Action input is reported instead of causing a traceback.
- GitHub Enterprise Server: the GraphQL address is derived correctly from `GITHUB_API_URL`.

## [0.2.2] - 2026-12-27

### Changed

- The Action is named "Acceptance Criteria Drift" so it can be listed on the GitHub
  Marketplace, where "ac-drift" clashes with an existing GitHub account. Workflows keep
  using `neknaut/ac-drift@v0`.

## [0.2.1] - 2026-12-27

### Changed

- On issue edits the Action now needs an "Acceptance criteria" section (or the heading set
  in `section`) and skips issues without one, so editing ordinary bug reports no longer
  produces comments. A section added or removed in an edit compares against nothing.
  New input `require-section` (`auto`, `true`, `false`).
- CI, release workflow and Action examples use actions/checkout@v7, setup-python@v7,
  upload-artifact@v7 and download-artifact@v8 (Node 24). Dependabot keeps them current.

### Fixed

- Files such as `AUDIT.java` or `BENEFIT.py` were taken for integration tests because
  of the `IT` suffix rule.
- The Action falls back to `python` where `python3` is missing (Windows runners).
- Packaging uses an SPDX license string; setuptools no longer warns.

## [0.2.0] - 2026-12-27

### Added

- `--issue OWNER/REPO#N` reads a GitHub issue or pull request body and its edit history,
  and compares the current text with the previous version, the first one, or the version
  at a date (`--issue-old`).
- Only the "Acceptance criteria" section is read when a document has one (English or
  Vietnamese, Markdown or bold headings); `--section` picks another heading.
- The GitHub Action comments on an issue when its criteria are edited, and updates that
  same comment on later edits. New inputs `old`, `new`, `section`, `comment` and
  `github-token`; new outputs `findings`, `high` and `untested`.
- Animated terminal demo in the README, generated from the real output by
  `docs/make_demo.py`.
- Documentation in `docs/`: writing criteria, how matching and scoring work, CLI and
  Action references.
- Release workflow: GitHub releases, a moving `v0` tag for the Action, and PyPI publishing
  through trusted publishing.
- Contributing guide, issue forms (including one for missed or wrong findings), pull
  request template and security policy.

### Changed

- Input errors (missing file or folder, git failure, unreadable glossary, unknown
  section) print one line and exit with code 2 instead of a traceback or exit code 1.

## [0.1.0] - 2026-12-27

### Added

- Compare two versions of acceptance criteria (bullets, numbered lists, `AC1:` IDs,
  ID'd headings, Gherkin scenarios) and pair them by ID, then by wording.
- Find tests that still assert the old version: numbers in any notation (`500,000`,
  `500.000`, `500k`, `30%`, `30 minutes`), boundary values, quoted strings and removed words.
- Split tests into individual units for Python, JavaScript/TypeScript, Go, Java, Kotlin,
  C#, Ruby, PHP, Rust, Swift, Scala, Dart and Gherkin `.feature` files.
- Report new values that no test uses yet.
- Vietnamese glossary so Vietnamese criteria match English test code.
- CLI with git mode (`--ac`, `--base`), text, Markdown and JSON output, and `--fail-on` for CI.
- GitHub Action, Claude Code skill and plugin manifest.

[0.7.1]: https://github.com/neknaut/ac-drift/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/neknaut/ac-drift/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/neknaut/ac-drift/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/neknaut/ac-drift/compare/v0.4.2...v0.5.0
[0.4.2]: https://github.com/neknaut/ac-drift/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/neknaut/ac-drift/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/neknaut/ac-drift/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/neknaut/ac-drift/compare/v0.2.2...v0.3.0
[0.2.2]: https://github.com/neknaut/ac-drift/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/neknaut/ac-drift/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/neknaut/ac-drift/releases/tag/v0.2.0
