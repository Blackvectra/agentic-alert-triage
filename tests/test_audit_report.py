"""triage.audit_report turns labelled audit sheets into rates. Expected values by hand."""
import csv

import pytest

from triage import audit, audit_report


def write(path, labels, config="C", case_ids=None):
    case_ids = case_ids or [f"AUTH-10{i}" for i in range(len(labels))]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=audit.COLUMNS)
        w.writeheader()
        for i, (label, cid) in enumerate(zip(labels, case_ids), 1):
            w.writerow({"sample_id": i, "config": config, "variant": "complete", "case_id": cid,
                        "claim_index": 0, "claim_text": "x", "evidence_ids": "E-1",
                        "evidence_records": "[]", "label": label, "note": ""})
    return path


def test_rates_by_hand(tmp_path):
    rows = audit_report.read_sheet(write(tmp_path / "s.csv", ["supports", "partly", "no", "Supports "]))
    [r] = audit_report.summarize(rows)
    assert (r["n"], r["supports"], r["partly"], r["no"]) == (4, 2, 1, 1)
    assert r["supports_rate"] == 0.5 and r["supports_or_partly_rate"] == 0.75
    low, high = r["supports_ci"]
    assert 0 <= low <= 0.5 <= high <= 1


def test_one_config_per_row_in_name_order(tmp_path):
    rows = (audit_report.read_sheet(write(tmp_path / "c.csv", ["no"], config="C"))
            + audit_report.read_sheet(write(tmp_path / "b.csv", ["supports"], config="B")))
    assert [r["config"] for r in audit_report.summarize(rows)] == ["B", "C"]


def test_unlabelled_rows_are_refused_and_named(tmp_path):
    with pytest.raises(ValueError, match="sample 2"):
        audit_report.read_sheet(write(tmp_path / "s.csv", ["supports", "", "maybe"]))


def test_markdown_has_a_row_per_config(tmp_path):
    rows = audit_report.read_sheet(write(tmp_path / "s.csv", ["supports", "no"]))
    table = audit_report.markdown(audit_report.summarize(rows))
    assert "| C | 2 | 1 | 0 | 1 | 50%" in table
