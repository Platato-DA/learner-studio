# Contribute one counterexample

A Study Pack is one public, original example. Two methods agree at first. Change one condition and show where their answers diverge.

## Try a red → green check

From the repository root, use Python 3.12. The checker uses only the standard library. It reads local files without starting the app, contacting a model or writing study records. With no path, `python -m deeptutor.packs check` checks only the three reviewed examples. For a draft, pass its file or directory to `python -m deeptutor.packs check <path>`.

Copy [ride.home.json](examples/ride.home.json) to its own directory outside the checkout. Keep the filename. Choose the commands for your shell.

**macOS or Linux** (use a physical home directory)

```sh
python3.12 -m deeptutor.packs check
DRAFT=$(mktemp -d "$HOME/ls-pack.XXXXXX") && cp packs/examples/ride.home.json "$DRAFT/"
python3.12 -m deeptutor.packs check "$DRAFT" --json
```

**Windows PowerShell** (with the Python launcher)

```powershell
$draft = Join-Path $HOME ("ls-pack-" + [guid]::NewGuid().ToString("N")); New-Item -ItemType Directory -Path $draft | Out-Null; Copy-Item -LiteralPath .\packs\examples\ride.home.json -Destination $draft; py -3.12 -m deeptutor.packs check $draft --json
```

1. Look for `"passed": 1`. For subsequent checks, rerun just the command starting with `python3.12` or `py -3.12` that ends in `--json`. Keep the same directory.
2. In the copy, change `"after": ["20","15"]` to `"after": ["20","20"]` and save as UTF-8 without a BOM. Expect exit 1, `E_EXPECT` at `/expect/after/1`, declared `"20"`, computed `"15"`. The index starts at zero.
3. Restore `"15"` and rerun. Exit 0 means the check passed.

Now try changing `backKmh` from 10 to 15. Let the old answers fail first. The new pairs are `["45/2","45/2"]` and `["45/2","20"]`.

## Choose an experiment

| Example and profile | Facts and single change | What to verify |
| --- | --- | --- |
| [Ride home](examples/ride.home.json) · `trip.home.v1` | `outKmh > backKmh > 0`, `outHours > 0`, integers up to 10000. Keep both speeds and the outbound time. Extend the equal-time return until home, without stopping. | Compare the simple mean with distance divided by elapsed time. Check equal distances independently with `2ab/(a+b)`. |
| [Blue books](examples/books.blue.json) · `cond_prob.grid.v1` | `total=100`, `1 ≤ both ≤ starred < blueAfter ≤ 100 − starred + both`. Initially as many blue books as stars. Give only unstarred books new blue covers. | Among blue books, how many have a star? Compare `both/starred` with `both/blue`. Count both, blue only, starred only and neither. |
| [Badges](examples/logic.badge.json) · `logic.necessity.v1` | Use distinct labels for `event` (E) and `required` (B). Start with both true. Keep B true and turn E false. | Compare B ⇒ E with E ⇒ B. Each Boolean reports whether the observation is consistent with that rule. Check all four observations. |

## Write a new file

- Start from the corresponding example and the [closed v1 schema](study-pack.v1.schema.json). Keep all ten fields, with `schema=1` and `split="public_training"`. Use a fresh lowercase dotted `id`, a matching `<id>.json` filename and `rev=1`. Bump the revision for a published change.
- Choose `locale` (`en` or `zh-CN`). Write a short `title`, an original sentence in `source.line` and a public `source.credit`. Keep `source.origin="original"` and `source.licenseRef="repo"`. Use plain NFC text. Omit hints that give away the answer, markup, scripts, links and paths.
- Supply only the listed `facts`. In `expect.before` and `expect.after`, put the candidate first and the reference second. Use reduced strings like `"4/5"` or `"15"`, or literal `true` and `false` for logic. The engine computes from facts and independently checks its work before comparing your pairs.
- Save one UTF-8 JSON object, up to 64 KiB and 12 levels deep. No BOM, duplicate keys, extra fields, floats or executable code. Check one file, or pass a directory of up to 256 regular JSON files. Scans are nonrecursive and reject links. Exit 1 identifies content errors. Exit 2 means usage, reading or verification failed. Report `E_ORACLE` with a minimal reproduction and keep your expected values intact.

## Share only what you can publish

Use the [counterexample form](../.github/ISSUE_TEMPLATE/counterexample.yml) for a proposal, including a new rule expressed in words. Include the original sentence, credit and an independent derivation. You may attach a minimal draft and sanitized output. Keep keys, private handouts, student data, class details and personal paths out of the file and logs.

Keep drafts outside `packs/examples/`. The packaging tests expect that directory to match the reviewed set. After review, maintainers add the file, register its revision, profile and canonical SHA-256 in [`BUILTINS`](../deeptutor/services/reasoning_labs/registry.py) and update the built-in and packaging tests together. See [Contributing](../CONTRIBUTING.md#contribute-a-study-pack).

The project distributes contributions under [AGPL-3.0-only](../LICENSE). The `repo` label records a reference. Reviewers still check authorship, rights, meaning, hints and both languages before including a pack. A passing check confirms the declared calculation. It does not install a case, certify the wording or assess a learner.
