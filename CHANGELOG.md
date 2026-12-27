# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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

[Unreleased]: https://github.com/neknaut/ac-drift/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/neknaut/ac-drift/releases/tag/v0.1.0
