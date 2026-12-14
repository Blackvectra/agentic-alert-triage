"""Claim-to-evidence audit, step 2: turn a labelled sheet into rates with intervals.

    python -m triage.audit_report audit_main.csv [audit_l4.csv ...]

Reads the sheets triage.audit wrote after a person filled in the label column with
supports, partly or no. For each config it reports how many sampled claims were labelled,
the share labelled supports, and the share labelled supports or partly, each with a 95%
bootstrap interval that resamples whole cases, as triage/report.py does (a case's claims
share one alert, so they are not independent).

Every sampled claim already counts as supported in the automatic score, so these shares
say how often that automatic "supported" holds up when a person reads the record.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

from .report import bootstrap_ci

LABELS = ("supports", "partly", "no")


def read_sheet(path: Path) -> list[dict]:
    """The sheet's rows. Refuses an empty or unknown label, naming every bad row at once."""
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    bad = []
    for r in rows:
        r["label"] = (r.get("label") or "").strip().lower()
        if r["label"] not in LABELS:
            bad.append(f"sample {r.get('sample_id')}: {r['label']!r}")
    if bad:
        raise ValueError(f"{path}: label each row supports, partly or no; not yet: " + "; ".join(bad))
    return rows


def _share(labels: tuple[str, ...]):
    def stat(rows: list[dict]) -> float | None:
        return sum(r["label"] in labels for r in rows) / len(rows) if rows else None
    return stat


def summarize(rows: list[dict]) -> list[dict]:
    """One result per config, in name order."""
    out = []
    for config in sorted({r["config"] for r in rows}):
        mine = [r for r in rows if r["config"] == config]
        counts = {label: sum(r["label"] == label for r in mine) for label in LABELS}
        full, any_ = _share(("supports",)), _share(("supports", "partly"))
        out.append({"config": config, "n": len(mine), **counts,
                    "supports_rate": full(mine), "supports_ci": bootstrap_ci(mine, full),
                    "supports_or_partly_rate": any_(mine),
                    "supports_or_partly_ci": bootstrap_ci(mine, any_)})
    return out


def _pct(v) -> str:
    return "n/a" if v is None else f"{100 * v:.0f}%"


def _ci(ci) -> str:
    return "n/a" if ci is None else f"{_pct(ci[0])} to {_pct(ci[1])}"


def markdown(results: list[dict]) -> str:
    lines = ["| Config | Claims | Supports | Partly | No | Supports (95% CI) | Supports or partly (95% CI) |",
             "|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['config']} | {r['n']} | {r['supports']} | {r['partly']} | {r['no']} "
                     f"| {_pct(r['supports_rate'])} ({_ci(r['supports_ci'])}) "
                     f"| {_pct(r['supports_or_partly_rate'])} ({_ci(r['supports_or_partly_ci'])}) |")
    return "\n".join(lines)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m triage.audit_report",
                                 description="Rates with intervals from labelled audit sheets.")
    ap.add_argument("sheets", nargs="+", help="labelled CSV sheets that triage.audit wrote")
    rows = []
    for sheet in ap.parse_args(argv).sheets:
        try:
            rows += read_sheet(Path(sheet))
        except (OSError, ValueError) as e:
            raise SystemExit(str(e)) from None
    print(markdown(summarize(rows)))


if __name__ == "__main__":
    main()
