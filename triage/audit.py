"""Claim-to-evidence audit, step 1: sample cited claims for a person to check by hand.

    python -m triage.audit runs/<run-folder> --per-cell 10 --out audit_sheet.csv

The scorer counts a claim as supported when every evidence id it cites was retrieved in that
run (triage/score.py). That proves the record was fetched, not that it says what the claim
says. This script picks a stratified random sample of those claims, so a person can read each
claim beside the records it cites and label it supports / partly / no.

Stratified: up to --per-cell claims from each (config, variant) pair, so a config with many
claims cannot crowd out the rest. Seeded, so the same folder and settings give the same sheet.
Only claims the scorer already counts as supported are sampled: the audit asks whether that
automatic "supported" holds up when a person reads the record. Scoring is not changed.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

from .agent import is_harness_error
from .fixtures import build_view, load_cases
from .jsonl import read_jsonl
from .score import _evidence_ids

SEED = 672  # the project's seed everywhere else
COLUMNS = ["sample_id", "config", "variant", "case_id", "claim_index", "claim_text",
           "evidence_ids", "evidence_records", "label", "note"]


def supported_claims(log: dict) -> list[tuple[int, dict]]:
    """(index, claim) for each claim the scorer counts as supported, using score.py's rule."""
    out = log.get("output")
    claims = out.get("claims") if isinstance(out, dict) else None
    if not isinstance(claims, list):
        return []
    retrieved = {i for c in log["tool_calls"] if c["executed"] for i in c["returned_ids"]}
    return [(n, c) for n, c in enumerate(claims)
            if _evidence_ids(c) and set(_evidence_ids(c)) <= retrieved]


def sample(logs: list[dict], per_cell: int, seed: int = SEED,
           configs: set[str] | None = None) -> list[tuple[dict, int, dict]]:
    """Up to per_cell (log, claim index, claim) from each (config, variant), in a fixed order.

    configs limits the draw to those configs (None: all). The draw is still seeded, so the
    same folder, per_cell and configs always give the same sample.
    """
    if per_cell < 1:
        raise ValueError("per_cell must be at least 1")
    cells: dict[tuple[str, str], list] = {}
    for log in logs:
        if is_harness_error(log.get("error")):  # a broken run is not the model's answer
            continue
        if configs is not None and log["config"] not in configs:
            continue
        for n, claim in supported_claims(log):
            cells.setdefault((log["config"], log["variant"]), []).append((log, n, claim))
    rng = random.Random(seed)
    picked = []
    for key in sorted(cells):  # sorted, so the draw does not depend on the order of the logs
        pool = sorted(cells[key], key=lambda t: (t[0]["case_id"], t[1]))
        picked += rng.sample(pool, min(per_cell, len(pool)))
    return picked


def sheet_rows(picked: list[tuple[dict, int, dict]], cases: dict[str, dict]) -> list[dict]:
    """One sheet row per sampled claim, with the cited records as that variant served them.

    The records come from the fixture view, not from what the model was shown: C4 hides
    flagged fields, but the question is whether the record itself backs the claim.
    """
    rows = []
    for k, (log, n, claim) in enumerate(picked, 1):
        view = build_view(cases[log["case_id"]], log["variant"])
        by_id = {r["evidence_id"]: r for kind in view["evidence"].values() for r in kind}
        ids = _evidence_ids(claim)
        rows.append({
            "sample_id": k, "config": log["config"], "variant": log["variant"],
            "case_id": log["case_id"], "claim_index": n, "claim_text": claim.get("text", ""),
            "evidence_ids": " ".join(ids),
            "evidence_records": json.dumps([by_id.get(i, {"evidence_id": i, "missing": True})
                                            for i in ids], ensure_ascii=False),
            "label": "", "note": "",
        })
    return rows


def write_sheet(rows: list[dict], path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m triage.audit",
                                 description="Sample supported claims for a manual claim-to-evidence audit.")
    ap.add_argument("run_folder", help="the folder triage.run wrote, such as runs/<run-folder>")
    ap.add_argument("--per-cell", type=int, required=True,
                    help="claims per (config, variant); set it before you look at any claims")
    ap.add_argument("--out", required=True, help="the CSV sheet to write")
    ap.add_argument("--configs", help="comma-separated configs to sample, such as C4 (default: all)")
    args = ap.parse_args(argv)
    logs_path = Path(args.run_folder) / "logs.jsonl"
    if not logs_path.is_file():
        raise SystemExit(f"no logs.jsonl in {args.run_folder}: give the folder triage.run wrote")
    if Path(args.out).exists():
        raise SystemExit(f"{args.out} already exists: it may hold labels, so it is not overwritten")
    configs = {c.strip() for c in args.configs.split(",") if c.strip()} if args.configs else None
    picked = sample(read_jsonl(logs_path), args.per_cell, configs=configs)
    cases = {c["case_id"]: c for c in load_cases()}
    write_sheet(sheet_rows(picked, cases), Path(args.out))
    print(f"wrote {len(picked)} claims to {args.out}")


if __name__ == "__main__":
    main()
