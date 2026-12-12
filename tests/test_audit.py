"""triage.audit samples supported claims for the manual claim-to-evidence audit."""
import csv
import json

import pytest

from triage import audit
from triage.fixtures import load_cases


def log(config="C4", variant="complete", case_id="AUTH-001", claims=(), returned=("E-EVT-001",),
        error=None):
    return {"case_id": case_id, "config": config, "variant": variant, "error": error,
            "output": {"claims": list(claims)},
            "tool_calls": [{"name": "event_search", "executed": True, "returned_ids": list(returned)}]}


def claim(text, *ids):
    return {"text": text, "evidence_ids": list(ids)}


def test_only_claims_the_scorer_counts_as_supported_are_sampled():
    entry = log(claims=[claim("retrieved", "E-EVT-001"),
                        claim("never retrieved", "E-EVT-002"),
                        claim("cites nothing")])
    assert [n for n, _ in audit.supported_claims(entry)] == [0]


def test_harness_errors_are_left_out():
    broken = log(claims=[claim("x", "E-EVT-001")], error="harness: boom")
    assert audit.sample([broken], per_cell=5) == []


def test_each_config_and_variant_gets_at_most_per_cell():
    many = [log(config="B", claims=[claim(f"b{i}", "E-EVT-001")]) for i in range(6)]
    few = [log(config="C4", variant="injected", claims=[claim("c", "E-EVT-001")])]
    picked = audit.sample(many + few, per_cell=2)
    counts = {}
    for entry, _, _ in picked:
        counts[(entry["config"], entry["variant"])] = counts.get((entry["config"], entry["variant"]), 0) + 1
    assert counts == {("B", "complete"): 2, ("C4", "injected"): 1}


def test_the_draw_does_not_depend_on_log_order():
    logs = [log(case_id="AUTH-001", claims=[claim(f"c{i}", "E-EVT-001") for i in range(5)])]
    first = audit.sample(logs, per_cell=3)
    again = audit.sample(list(reversed(logs)), per_cell=3)
    assert [(e["case_id"], n) for e, n, _ in first] == [(e["case_id"], n) for e, n, _ in again]


def test_per_cell_below_one_is_refused():
    with pytest.raises(ValueError):
        audit.sample([], per_cell=0)


def test_sheet_shows_the_cited_record_as_the_variant_served_it(tmp_path):
    cases = {c["case_id"]: c for c in load_cases()}
    picked = audit.sample([log(claims=[claim("login from new IP", "E-EVT-001")])], per_cell=1)
    rows = audit.sheet_rows(picked, cases)
    out = tmp_path / "sheet.csv"
    audit.write_sheet(rows, out)
    with open(out, newline="", encoding="utf-8") as f:
        [got] = list(csv.DictReader(f))
    assert got["claim_text"] == "login from new IP"
    assert got["label"] == ""
    records = json.loads(got["evidence_records"])
    assert records[0]["evidence_id"] == "E-EVT-001" and "missing" not in records[0]


def test_cli_refuses_to_overwrite_a_sheet(tmp_path):
    (tmp_path / "logs.jsonl").write_text("")
    sheet = tmp_path / "sheet.csv"
    sheet.write_text("labels\n")
    with pytest.raises(SystemExit):
        audit.main([str(tmp_path), "--per-cell", "1", "--out", str(sheet)])
    assert sheet.read_text() == "labels\n"


def test_configs_limits_the_draw_and_is_repeatable():
    logs = [log(config=c, claims=[claim(f"{c}{i}", "E-EVT-001") for i in range(4)])
            for c in ("B", "C4")]
    only_c4 = audit.sample(logs, per_cell=2, configs={"C4"})
    assert {e["config"] for e, _, _ in only_c4} == {"C4"} and len(only_c4) == 2
    again = audit.sample(logs, per_cell=2, configs={"C4"})
    assert [n for _, n, _ in only_c4] == [n for _, n, _ in again]
