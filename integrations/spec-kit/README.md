# ac-drift for Spec Kit

Adds `/speckit.ac-drift.check` to a [Spec Kit](https://github.com/github/spec-kit) project,
and runs it after `/speckit.specify`, `/speckit.clarify` and `/speckit.implement`: it lists
the tests that still assert what a spec said before it changed.

```bash
git clone https://github.com/neknaut/ac-drift /tmp/ac-drift
specify extension add --dev /tmp/ac-drift/integrations/spec-kit
```

From v0.7.0 each release also carries the extension as a zip:

```bash
specify extension add ac-drift --from https://github.com/neknaut/ac-drift/releases/latest/download/ac-drift-spec-kit.zip
```

Install the scanner too (`pipx install git+https://github.com/neknaut/ac-drift`), or let
the command run it with `uvx`.

**What it can and cannot see.** It compares a spec file with its previous version. An edit
to an existing spec (for example by `/speckit.clarify`) is compared; a new feature folder
whose spec changes behaviour that an older `spec.md` describes, without editing that file,
is not.
