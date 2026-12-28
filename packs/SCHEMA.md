# Contribute one counterexample

A Study Pack is one public, original example. Two methods agree at first. Change one condition and show where their answers diverge.

## Try a red → green check

From the repository root, use Python 3.12. The checker uses only the standard library. It reads local files without starting the app, contacting a model or writing study records. With no path, `python -m deeptutor.packs check` checks only the 13 built-in counterexample labs. For a draft, pass its file or directory to `python -m deeptutor.packs check <path>`.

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
| [Screening](examples/bayes.screening.json) · `bayes.base_rate.v1` | Start at 50% prevalence. Lower prevalence while keeping sensitivity and specificity equal and fixed. All four counts must be whole. | Contrast the fraction testing positive among cases with the fraction of cases among positive tests. False positives must now outnumber true positives. |
| [Clinics](examples/simpson.clinic.json) · `simpson.reversals.v1` | Start with equal group sizes. Increase A’s severe share and decrease B’s by the same amount. Keep each group’s recovery rate fixed. | Compare A/B using actual counts and equal weights. A must lead in each group and B overall after the change. |
| [Selection](examples/berkson.filter.json) · `causal.collider.v1` | Begin with four positive independent counts. Admit anyone passing at least one test. | Compare the accuracy pass rate among speed-passers with the rate among all admitted players. |
| [Two flips](examples/ergodic.gamble.json) · `decision.ergodicity.v1` | Replace a steady gain with independent fair flips at the same expected rate. Stake the same fraction of current points each time. | Compare the mean across four paths with one head and one tail. At full stake, gains exceed losses in magnitude but the mixed path ends below one. |
| [Cube shell](examples/highdim.shell.json) · `geometry.shell_volume.v1` | Keep a fraction r of each axis centered. Raise dimension from one to 2–12. | Compare the one-axis estimate with the volume outside the core, checked by binomial expansion. |
| [Series](examples/series.rearrangement.json) · `calculus.series_rearrangement.v1` | Take 2–6 groups of 2–4 positive terms followed by one negative, preserving each sign’s order. Exclude (6, 4). | Compare partial sums after equal numbers of groups. Check the term counts and harmonic-number identity. |
| [Hash buckets](examples/hash.birthday.json) · `cs.birthday_collision.v1` | Assign keys independently and uniformly. Increase the count from two to at most ten and no more than the bucket count. | Distinguish the expected number matching the first key, a collision with that key and any colliding pair. |
| [Rounding](examples/float.cancel.json) · `cs.precision_cancel.v1` | Increase A while keeping B fixed. Use 2–8 significant decimal digits and round ties to even after each operation. | Trace both (A + B) − A and B + (A − A), including the first rounding step. |
| [Shortcut](examples/braess.shortcut.json) · `game.braess_paradox.v1` | Open a free directed link A→B. For q = commuters / ratePerMin, require q < fixedMinutes < 3q/2. | Compare the old equal split with the new continuous-flow equilibrium. Check unilateral deviations. |
| [Two fires](examples/law.overdetermination.json) · `logic.but_for_causation.v1` | Add a simultaneous, independent cause B. Either cause alone suffices. Use distinct visible event and outcome labels. | Compare removing A with testing A’s membership in a minimal sufficient set. This models factual causation only. |

## Write a new file

- Start from the corresponding example and the [closed v1 schema](study-pack.v1.schema.json). Keep all ten fields, with `schema=1` and `split="public_training"`. Use a fresh lowercase dotted `id`, a matching `<id>.json` filename and `rev=1`. Bump the revision for a published change.
- Choose `locale` (`en` or `zh-CN`). Write a short `title`, an original sentence in `source.line` and a public `source.credit`. Keep `source.origin="original"` and `source.licenseRef="repo"`. Use plain NFC text. Omit hints that give away the answer, markup, scripts, links and paths.
- Supply only the listed `facts`. In `expect.before` and `expect.after`, put the candidate first and the reference second. Limit each numerator and denominator to 16 digits. Use reduced strings like `"4/5"` or `"15"`, or literal `true` and `false` for logic. The engine computes from facts and independently checks its work before comparing your pairs.
- Save one UTF-8 JSON object, up to 64 KiB and 12 levels deep. No BOM, duplicate keys, extra fields, floats or executable code. Check one file, or pass a directory of up to 256 regular JSON files. Scans are nonrecursive and reject links. Exit 1 identifies content errors. Exit 2 means usage, reading or verification failed. Report `E_ORACLE` with a minimal reproduction and keep your expected values intact.

## Share only what you can publish

Use the [counterexample form](../.github/ISSUE_TEMPLATE/counterexample.yml) for a proposal, including a new rule expressed in words. Include the original sentence, credit and an independent derivation. You may attach a minimal draft and sanitized output. Keep keys, private handouts, student data, class details and personal paths out of the file and logs.

Keep drafts outside `packs/examples/`. The packaging tests expect that directory to match the reviewed set. After review, maintainers add the file, register its revision, profile and canonical SHA-256 in [`BUILTINS`](../deeptutor/services/reasoning_labs/registry.py) and update the built-in and packaging tests together. See [Contributing](../CONTRIBUTING.md#contribute-a-study-pack).

The project distributes contributions under [AGPL-3.0-only](../LICENSE). The `repo` label records a reference. Reviewers still check authorship, rights, meaning, hints and both languages before including a pack. A passing check confirms the declared calculation. It does not install a case, certify the wording or assess a learner.
