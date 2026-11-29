"""Step 6: the prompts and fixtures are frozen before the held-out run."""
import json

import pytest

from triage import freeze


def test_prompts_and_fixtures_match_frozen_json():
    # Fails on any prompt, tool or case change. If the change is meant, the freeze is
    # broken on purpose: ask the user, then rerun `python -m triage.freeze --write <name>`.
    assert freeze.mismatches() == []


def test_a_changed_case_file_is_reported(tmp_path):
    cases = tmp_path / "cases"
    cases.mkdir()
    (cases / "X-001.json").write_text('{"a": 1}\n')
    frozen = tmp_path / "FROZEN.json"
    frozen.write_text(json.dumps(freeze.current(cases)))
    (cases / "X-001.json").write_text('{"a": 2}\n')
    assert freeze.mismatches(frozen, cases) == ["fixtures"]


def test_c2_and_c3_fingerprints_differ_and_cover_their_code(monkeypatch):
    from triage import agent
    before = {c: agent.prompt_fingerprint(c) for c in ("B", "C", "C2", "C3")}
    assert before["C2"] != before["C3"]  # same prompt and tools, different code
    monkeypatch.setattr(agent, "MAX_PUSHBACKS", 3)  # a code-only change
    after = {c: agent.prompt_fingerprint(c) for c in ("B", "C", "C2", "C3")}
    assert after["C2"] != before["C2"] and after["C3"] != before["C3"]
    assert (after["B"], after["C"]) == (before["B"], before["C"])  # main configs untouched


def test_a_run_can_name_the_code_it_used():
    from triage.build import code_commit
    commit = code_commit()
    assert commit == "unknown" or len(commit.removesuffix("-dirty")) == 40


# --- Freezing by name: `python -m triage.freeze --write C4` ---


def _frozen_with(tmp_path, **old):
    """A FROZEN.json that matches the code now, except the entries given as old values."""
    data = freeze.current()
    for name, value in old.items():
        if name == "fixtures":
            data["fixtures"] = value
        else:
            data["prompts"][name] = value
    path = tmp_path / "FROZEN.json"
    path.write_text(json.dumps(data))
    return path


def test_write_records_the_config_it_names(tmp_path):
    frozen = _frozen_with(tmp_path, C4="before the fix")
    freeze.write(["C4"], frozen)
    assert json.loads(frozen.read_text()) == freeze.current()


def test_write_refuses_while_something_it_was_not_asked_to_freeze_has_changed(tmp_path):
    # Freezing C4 must never re-record a changed C2 or changed cases on the side.
    frozen = _frozen_with(tmp_path, C4="before the fix", C2="filed result", fixtures="old cases")
    before = frozen.read_text()
    with pytest.raises(SystemExit) as err:
        freeze.write(["C4"], frozen)
    assert "C2, fixtures" in str(err.value)
    assert frozen.read_text() == before   # nothing written


def test_write_can_freeze_new_cases_when_asked_by_name(tmp_path):
    frozen = _frozen_with(tmp_path, fixtures="old cases")
    freeze.write(["fixtures"], frozen)
    assert json.loads(frozen.read_text())["fixtures"] == freeze.current()["fixtures"]


def test_write_needs_names_it_knows(tmp_path, monkeypatch):
    frozen = _frozen_with(tmp_path, C4="before the fix")
    monkeypatch.setattr(freeze, "FROZEN", frozen)
    before = frozen.read_text()
    for argv, says in ((["--write"], "name what to freeze"), (["--write", "C5"], "unknown name C5")):
        with pytest.raises(SystemExit) as err:
            freeze.main(argv)
        assert says in str(err.value)
    assert frozen.read_text() == before


# --- Not frozen yet (ADR 0014: C4 is frozen only after its dev runs) ---


def test_a_config_not_frozen_yet_is_not_a_change(tmp_path):
    frozen = _frozen_with(tmp_path)
    data = json.loads(frozen.read_text())
    del data["prompts"]["C4"]
    frozen.write_text(json.dumps(data))
    assert freeze.mismatches(frozen) == []
    assert freeze.not_frozen(frozen) == ["C4"]
    freeze.write(["C4"], frozen)            # freezing it is the same command as re-recording
    assert freeze.not_frozen(frozen) == []


def test_the_configs_with_filed_held_out_results_stay_frozen():
    frozen = json.loads(freeze.FROZEN.read_text())["prompts"]
    assert {"A", "B", "C", "C2", "C3"} <= set(frozen)
