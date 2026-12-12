"""Run case x variant x config, write one JSONL log line per run, then score.

  python -m triage.run --split dev --family suspicious_auth                 # free scripted demo
  python -m triage.run --model ollama:qwen2.5:7b --dry-run                  # 9 real runs on AUTH-001
  python -m triage.run --model ollama:qwen2.5:7b --split heldout --out runs/heldout   # resumable

Re-running with the same --out skips runs already logged, so an interrupted
session (e.g. a Colab disconnect) picks up where it stopped. A held-out run first
checks that its configs are frozen and the code is committed, and refuses otherwise.
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import freeze
from .agent import (
    ANSWER_PARSER_VERSION,
    MAIN_CONFIGS,
    PROMPTS,
    Final,
    OllamaModel,
    ScriptedModel,
    ToolCall,
    is_harness_error,
    prompt_fingerprint,
    run_case,
)
from .build import code_commit
from .fixtures import ROOT, VARIANTS, build_view, load_cases
from .jsonl import read_jsonl
from .score import score_run

CONFIGS = MAIN_CONFIGS  # default run; the exploratory C2, C3 and C4 only with --configs
PLANNED_HELDOUT_CASES = 30  # the proposal's held-out set: 30 x 3 variants x 3 configs = 270 runs
DRY_RUN_CASE = "AUTH-001"


def demo_model() -> ScriptedModel:
    """Fixed script to exercise the harness end to end without any model."""
    answer = {"disposition": "true_positive", "abstain": False, "summary": "demo",
              "claims": [{"text": "MFA denied then approved from new IP", "evidence_ids": ["E-EVT-002", "E-EVT-003"]}],
              "proposed_actions": []}
    return ScriptedModel(script=[ToolCall("event_search", {"user": "jdoe@example.org"}),
                                 Final(json.dumps(answer))], name="scripted-demo")


def check_model_name(name: str) -> None:
    """Fail fast on a malformed model name (e.g. a typo in the notebook's settings cell)."""
    ok = name == "scripted-demo" or any(
        name.startswith(prefix) and len(name) > len(prefix) for prefix in ("ollama:", "anthropic:"))
    if not ok:
        raise SystemExit(f"unknown model '{name}': use scripted-demo, ollama:<tag> or anthropic:<model-id>")


def check_configs(text: str) -> tuple[str, ...]:
    """Turn "B,C3,C4" into ("B", "C3", "C4"), failing fast on a typo (the notebook checks it at setup)."""
    configs = tuple(c.strip() for c in text.split(","))
    if "" in configs:
        raise SystemExit(f"empty config name in '{text}': use names separated by commas, such as B,C3,C4")
    unknown = [c for c in configs if c not in PROMPTS]
    if unknown:
        raise SystemExit(f"unknown config(s) {', '.join(unknown)}: choose from {', '.join(PROMPTS)}")
    twice = sorted({c for c in configs if configs.count(c) > 1})
    if twice:  # each run would be made and logged twice
        raise SystemExit(f"config {', '.join(twice)} more than once in '{text}'")
    return configs


def check_heldout_ready(configs: tuple[str, ...]) -> None:
    """Refuse a held-out run unless its configs are frozen and its code is committed (step 6).

    The held-out set is run once, so every result must come from frozen code that the logged
    commit points back to. All problems are named at once, so one round of fixes is enough.
    """
    problems = []
    later = [c for c in freeze.not_frozen(freeze.FROZEN) if c in configs]
    if later:
        problems.append(f"not frozen yet: {', '.join(later)} (frozen after its dev runs, ADR 0014)")
    changed = [n for n in freeze.mismatches(freeze.FROZEN) if n in configs or n == "fixtures"]
    if changed:
        problems.append(f"changed since the freeze: {', '.join(changed)} (python -m triage.freeze shows it)")
    commit = code_commit()
    if commit == "unknown":
        problems.append("the code commit is unknown, so the logs could not name the code that made them")
    elif commit.endswith("-dirty"):
        problems.append("uncommitted changes: commit them first, so the logged commit is the code that ran")
    if problems:
        raise SystemExit("held-out run refused:\n  " + "\n  ".join(problems))


def gpu_name() -> str:
    """The GPU this machine has, as nvidia-smi names it: "none" without nvidia-smi, "unknown" if it fails."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                             capture_output=True, text=True, check=True, timeout=60).stdout
    except FileNotFoundError:
        return "none"  # no NVIDIA driver here (a laptop, CI)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return ", ".join(sorted({n.strip() for n in out.splitlines() if n.strip()})) or "unknown"


def _check_same_gpu(out_dir: Path, gpu: str, heldout: bool) -> None:
    """A held-out folder resumes only on the GPU its earlier runs used; a dev folder only warns.

    Colab can hand out a different GPU after a disconnect (C4's first dev run got an L4), and
    run time, and sometimes the answers, differ between GPUs.
    """
    earlier = _earlier(out_dir, "gpu", gpu)
    if not earlier:
        return
    note = f"this folder's earlier runs used {', '.join(earlier)}, this machine has {gpu}"
    if heldout:
        raise SystemExit(f"held-out run refused: {note}. One held-out result must come from one GPU: "
                         "switch the runtime back (Runtime > Change runtime type) and run again.")
    print(f"WARNING: {note}; the report lists both")


def _check_same_commit(out_dir: Path, commit: str, heldout: bool) -> None:
    """A held-out folder resumes only at the commit its earlier runs used; a dev folder only warns.

    A change between sessions (a fix, a new guard) would otherwise be mixed into one set of
    numbers without the report showing it. A "-dirty" commit cannot show which uncommitted
    changes ran, which is one reason the held-out preflight refuses it.
    """
    earlier = _earlier(out_dir, "code_commit", commit)
    if not earlier:
        return
    note = f"this folder's earlier runs used code at {', '.join(earlier)}, this run's code is at {commit}"
    if heldout:
        raise SystemExit(f"held-out run refused: {note}. One held-out result must come from one commit: "
                         "check out the commit the folder started with (git checkout <commit>) and run again.")
    print(f"WARNING: {note}; the report lists both")


def _earlier(out_dir: Path, field: str, now: str) -> list[str]:
    """The values of `field` in this folder's earlier runs, other than `now`.

    A line from before the field existed counts as "not recorded": it cannot show it matches.
    """
    logs_path = out_dir / "logs.jsonl"
    logs = read_jsonl(logs_path) if logs_path.exists() else []
    return sorted({l.get(field, "not recorded") for l in logs} - {now})


def get_model(name: str, host: str = "http://localhost:11434"):
    """Return a factory that makes a fresh model per run (adapters keep per-run state)."""
    check_model_name(name)
    if name == "scripted-demo":
        return demo_model
    if name.startswith("ollama:"):
        tag = name.split(":", 1)[1]
        return lambda: OllamaModel(model_id=tag, host=host)
    if name.startswith("anthropic:"):
        import anthropic  # optional dependency: pip install -e ".[anthropic]"

        from .agent import AnthropicModel
        client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
        model_id = name.split(":", 1)[1]
        return lambda: AnthropicModel(client=client, model_id=model_id)
    raise SystemExit(f"unknown model '{name}': use scripted-demo, ollama:<tag> or anthropic:<model-id>")


def _key(row: dict) -> tuple:
    return (row["case_id"], row["variant"], row["config"])


def _time_left(new_logs: list, remaining: int) -> str:
    """A rough "about N min left" for the progress line; empty after the last run."""
    if not remaining:
        return ""
    # The middle run time, not the average: the first run also loads the model and is much slower.
    typical = statistics.median(l["latency_s"] for l in new_logs)
    return f"  about {max(1, round(typical * remaining / 60))} min left"


def _prepare_resume(out_dir: Path) -> set:
    """Keep only complete runs (a log without a harness error AND a score) and return their keys.

    Incomplete runs are removed from both files so they are rerun once, never duplicated.
    """
    logs_path, scores_path = out_dir / "logs.jsonl", out_dir / "scores.jsonl"
    logs = read_jsonl(logs_path) if logs_path.exists() else []
    scores = read_jsonl(scores_path) if scores_path.exists() else []
    scored = {_key(s) for s in scores}
    # Done = scored, no harness error, made with the current prompts and tools, and read by
    # the current answer parser (a log from before the version was recorded has none).
    # Every known config, not only the ones planned now: a C2 run saved in this folder must
    # survive a later A/B/C run (ADR 0012).
    current = {cfg: prompt_fingerprint(cfg) for cfg in PROMPTS}
    done = {_key(l) for l in logs
            if _key(l) in scored and not is_harness_error(l["error"])
            and l.get("prompt_sha256") == current.get(l["config"])
            and l.get("answer_parser") == ANSWER_PARSER_VERSION}

    def keep(rows):
        seen, kept = set(), []
        for r in rows:
            if _key(r) in done and _key(r) not in seen:
                seen.add(_key(r))
                kept.append(r)
        return kept

    for path, rows in ((logs_path, logs), (scores_path, scores)):
        if path.exists():
            path.write_text("".join(json.dumps(r) + "\n" for r in keep(rows)))
    return done


def _print_projection(logs: list[dict], price_in: float | None, price_out: float | None,
                      heldout_cases: int, configs: tuple[str, ...]) -> None:
    """Scale the dry run up to a held-out pass of the same configs (A,B,C: 270 runs; all six: 540)."""
    n = len(logs)
    print(f"\n{'config':6} {'runs':>4} {'in tok/run':>11} {'out tok/run':>12} {'sec/run':>8} {'steps/run':>10}")
    for cfg in configs:
        rs = [l for l in logs if l["config"] == cfg]
        if not rs:
            continue
        k = len(rs)
        print(f"{cfg:6} {k:>4} {sum(l['input_tokens'] for l in rs) / k:>11.0f} "
              f"{sum(l['output_tokens'] for l in rs) / k:>12.0f} {sum(l['latency_s'] for l in rs) / k:>8.1f} "
              f"{sum(len(l.get('stop_reasons', [])) for l in rs) / k:>10.1f}")
    if heldout_cases:
        cases, label = heldout_cases, f"{heldout_cases} held-out cases"
    else:
        cases, label = PLANNED_HELDOUT_CASES, f"planned {PLANNED_HELDOUT_CASES} held-out cases; none written yet"
    target = cases * len(VARIANTS) * len(configs)
    scale = target / n
    tin = sum(l["input_tokens"] for l in logs) * scale
    tout = sum(l["output_tokens"] for l in logs) * scale
    hours = sum(l["latency_s"] for l in logs) * scale / 3600
    print(f"\nprojected for {target} runs ({label}): {tin:,.0f} input tokens, {tout:,.0f} output tokens, "
          f"~{hours:.1f} hours of model time")
    if price_in is not None and price_out is not None:
        print(f"projected cost: ${(tin * price_in + tout * price_out) / 1e6:,.2f} "
              f"(at ${price_in}/M input, ${price_out}/M output)")
    print("Projection assumes held-out cases behave like this sample; treat it as a rough estimate.")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=["dev", "heldout"], help="default: dev")
    ap.add_argument("--family")
    ap.add_argument("--model", default="scripted-demo", help="scripted-demo | ollama:<tag> | anthropic:<model-id>")
    ap.add_argument("--host", default="http://localhost:11434", help="Ollama server URL")
    ap.add_argument("--out", help="output directory; reuse it to resume an interrupted run")
    ap.add_argument("--dry-run", action="store_true", help=f"run {DRY_RUN_CASE} only and project to the held-out pass")
    ap.add_argument("--price-in", type=float, help="USD per million input tokens (paid models only)")
    ap.add_argument("--price-out", type=float, help="USD per million output tokens (paid models only)")
    ap.add_argument("--configs", default=",".join(CONFIGS),
                    help="comma-separated configs to run (default: A,B,C; the exploratory C2, C3 and C4 only on request)")
    args = ap.parse_args(argv)
    configs = check_configs(args.configs)
    if args.split == "heldout" and not args.dry_run:
        check_heldout_ready(configs)  # before any folder or run is made

    make_model = get_model(args.model, args.host)
    if args.out:
        out_dir = Path(args.out)
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        label = "dryrun" if args.dry_run else (args.split or "dev")
        out_dir = ROOT / "runs" / f"{stamp}_{label}_{args.model.replace(':', '-')}"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        if args.split or args.family:
            print(f"--dry-run always uses {DRY_RUN_CASE}; ignoring --split/--family")
        cases = [c for c in load_cases() if c["case_id"] == DRY_RUN_CASE]
    else:
        cases = load_cases(args.split or "dev", args.family)

    done = _prepare_resume(out_dir)  # keeps only complete runs, so the checks below see only those
    commit, gpu = code_commit(), gpu_name()
    heldout = args.split == "heldout" and not args.dry_run
    _check_same_gpu(out_dir, gpu, heldout)
    _check_same_commit(out_dir, commit, heldout)
    new_logs = []
    planned = [(case["case_id"], variant, config) for case in cases for variant in VARIANTS for config in configs]
    total = len(planned)
    # Start from what an earlier session already finished, so the counter and the time left
    # only ever count runs that are still to do.
    finished = sum(key in done for key in planned)
    with open(out_dir / "logs.jsonl", "a") as logs, open(out_dir / "scores.jsonl", "a") as scores:
        for case in cases:
            for variant in VARIANTS:
                view = build_view(case, variant)
                for config in configs:
                    if (case["case_id"], variant, config) in done:
                        continue
                    log = run_case(case, variant, config, make_model(), view)  # fresh model per run
                    log["code_commit"] = commit  # which code made this run (retro, 2026-11-28)
                    log["gpu"] = gpu  # which GPU made it (retro, 2026-11-29)
                    logs.write(json.dumps(log) + "\n")
                    scores.write(json.dumps(score_run(log, case)) + "\n")
                    logs.flush(), scores.flush()  # survive a disconnect mid-batch
                    new_logs.append(log)
                    finished += 1
                    print(f"[{finished:{len(str(total))}}/{total}] {case['case_id']} {variant:9} {config}  "
                          f"{log['latency_s']:6.1f}s  error={log['error']}"
                          f"{_time_left(new_logs, total - finished)}", flush=True)

    print(f"{len(new_logs)} new runs, {total - len(new_logs)} already done -> {out_dir} (code {commit[:12]}, GPU {gpu})")
    failed = sum(is_harness_error(l["error"]) for l in new_logs)
    if failed:
        print(f"WARNING: {failed} harness errors; rerun the same --out to retry")
    if args.dry_run and new_logs:
        _print_projection(new_logs, args.price_in, args.price_out, len(load_cases("heldout")), configs)


if __name__ == "__main__":
    main()
