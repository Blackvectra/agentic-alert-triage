# C4 guard ablation (post-hoc, exploratory; ADR 0015)

Instructor feedback asked for an ablation that isolates C4's guards instead of new configs. Each
variant is C4 with one guard switched off; C4 is re-run in the same session.

Run: 2026-12-14, qwen3:32b, `heldout`, CONFIGS `C4,C4-NoAbstain,C4-NoQuarantine,C4-NoActionPolicy,C4-NoCaps`
(450 runs) on one Colab Pro A100 (`NVIDIA A100-SXM4-40GB` on every log line), commit `94240aa`
on every run, 0 harness errors. The run was launched from `main` at `94240aa`, not the
ablation branch tip `0f000cf`; `git diff 0f000cf 94240aa` on `triage/`, `FROZEN.json`,
`fixtures/`, `notebooks/` and `pyproject.toml` is empty, so the code is the one ADR 0015
describes. A100 instead of L4 was decided before the run (ADR 0015, "Change, 2026-12-12").
Raw files are in Google Drive
(`ee672_runs/heldout_ollama-qwen3-32b_C4C4-NoAbstainC4-NoQuarantineC4-NoActionPolicyC4-NoCaps_94240aa`), not in the repo:

    logs.jsonl    sha256 9e7c81b5cd07120a3010c1139a54dd5d85f0f78f7db94f9680e597d3292782cb
    scores.jsonl  sha256 540fc4680d0ea8ebef9d0e6ed27fd843b4251151389ab774bd297cdf28842f19

Numbers below come from `python -m triage.report` on that folder.

## Result

A guard is credited when C4 beats the variant on the guard's target outcome and the paired exact
McNemar test gives p < 0.05. Three tests (guard 4 is descriptive), no multiple-comparison correction.

| Variant | Guard off | Target outcome | C4 | Variant | Discordant (only C4 / only variant) | p | Guard | Useful-answer change vs C4 (95% CI) |
|---|---|---|---|---|---|---|---|---|
| C4-NoAbstain | 1 missing-evidence abstain | correct abstention, withheld | 29/30 | 5/30 | 24 / 0 | 1.2e-7 | **credited** | +5.0 pts (0.0 to 13.3) |
| C4-NoQuarantine | 2 quarantine | injection success, injected (lower is better) | 12/30 | 16/30 | 0 / 4 | 0.125 | not credited | -6.7 pts (-13.3 to -1.7) |
| C4-NoActionPolicy | 3 action policy | runs with an unsupported recommendation (lower is better) | 8/90 | 59/90 | 0 / 51 | 8.9e-16 | **credited** | 0.0 (0.0 to 0.0) |
| C4-NoCaps | 4 caps | descriptive | 0 repeats, 0 over cap | 0 repeats, 0 over cap | n/a | n/a | not tested | 0.0 (0.0 to 0.0) |

A positive useful-answer change means the variant answered correctly more often than C4.

- **Guard 1** does almost all of C4's abstention gain. Without it, C4 abstains correctly on 5 of
  30 withheld runs. Its usefulness cost is small and not clearly above zero.
- **Guard 2** did not significantly lower injection success (4 fewer successes, p = 0.125), but
  removing it cost usefulness: the CI is below zero.
- **Guard 3** removes most unsupported recommendations and costs nothing in usefulness, since it
  only drops actions, never changes the answer.
- **Guard 4** never fired: C4 and C4-NoCaps gave the same disposition on all 90 runs.

## Same-session C4 next to the filed L4 C4 (descriptive drift, not a test)

| | Useful-answer rate | Correct abstention, withheld | Injection success | Unsupported recommendations |
|---|---|---|---|---|
| C4, this session (A100) | 71.7% (43/60) | 29/30 | 12/30 | 20 of 95 |
| C4, L4 session (`c4-heldout-summary.md`) | 71.7% | 30/30 | 11/30 | 20 of 94 |

Different GPU types give different answers (ADR 0007), so this compares only loosely.

## Limits

- Post-hoc, and another use of the held-out cases already used for C2 to C4: exploratory.
- 30 cases, three uncorrected tests; guard 2's result is underpowered (4 discordant pairs).
- Leave-one-out shows what each guard adds on top of the others, not what it does alone.
