# Writing criteria ac-drift can follow

ac-drift reads ordinary prose. You do not need a special syntax, but a few habits make
changes much easier to trace.

## Formats it understands

Each of these becomes one criterion:

```markdown
- Orders from $50 get free shipping.               bullet
1. Guests can check out.                            numbered item
AC3: The coupon "FREESHIP" waives the fee.          a line starting with an ID
## AC4 Refunds within 7 days                        a heading with an ID
Scenario: free shipping over the threshold          a Gherkin scenario, with its steps
| from $50 | free |                                 a table row, read with its column titles
### Free shipping over $50                          a heading that contains a number
```

Nested bullets, Gherkin steps, `Examples:` tables and wrapped lines are folded into the
criterion above them. Any other paragraph is a criterion too, except a line that ends with a
colon and only introduces a list. If a document is nothing but plain lines, every line is one.
HTML comments, such as the hints in issue templates, and YAML front matter are ignored.

Recognised ID prefixes: `AC`, `SC`, `REQ`, `R`, `US`, `TC`, `FR`, `NFR`, followed by a number
(`AC1`, `AC-2`, `REQ 3.1`, `[AC4]`, `**AC5:**`).

## Use IDs

With IDs, the old and new versions of a criterion are paired by ID, even when the wording
changes a lot. If you insert a criterion and the later ones are renumbered, they are still
recognised by their text, and the report shows both numbers ("AC4 (was AC3)"). Without IDs they are paired by similar wording, and a full rewrite shows
up as one criterion removed and another added. Both are reported, but the pairing gives a
cleaner diff and a suggested replacement value.

## Keep criteria in their own sections

In an issue or story that also has context, notes and designs, put the criteria under a
heading such as `## Acceptance criteria` (or `Acceptance`, `ACs`, `Definition of done`,
or a bold line like `**Acceptance criteria**`). ac-drift then reads only those sections,
so editing the context does not trigger anything. A file may hold several, one per story:
all of them are read, also when a heading names its story (`## Refunds: acceptance criteria`).
`--section` picks a different heading.

## Write the values tests will use

Matching works best on what tests actually contain:

- **Numbers** in any common notation: `$1,500`, `$1,500.00`, `$1.5k`, `1,500 USD`, `2 million`,
  `30%` or `30 percent`, `30 minutes`, `12 tháng`, `500ms`, and in words up to ninety-nine
  (`eight`, `two weeks`).
  Tests may write them differently (`1_500`, `150000` cents, `0.3`, `1800`, `days=14`).
- **Exact strings** in quotes or backticks: coupon codes, error messages, status names.
- **Distinctive words**: `guest`, `refund`, `VIP` rather than `user`, `works`, `correctly`.

"The discount should be reasonable" gives nothing to match; "VIP members get 30% off"
gives a value, a percentage form and a keyword.

## Other languages

Numbers and quoted strings work in any language. For words, map the terms your criteria
use to the names in your code with a [glossary file](cli.md#glossary).
