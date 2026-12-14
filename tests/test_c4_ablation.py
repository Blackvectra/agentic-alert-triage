"""C4 guard ablation (ADR 0015): each variant is C4 with exactly one guard switched off.

Each test runs the same script under C4 and under one variant: the switched-off guard no longer
acts, and the other three still do.
"""
import pytest

from tests.test_c4_run import CASE, FULL, USER, Costly, Recorder, _final
from triage import agent
from triage.agent import ScriptedModel, run_case
from triage.fixtures import build_view


def _run(config, script, variant="complete", model=None):
    model = model or ScriptedModel(script)
    return run_case(CASE, variant, config, model, build_view(CASE, variant))


def test_four_variants_one_per_guard_with_c4s_prompt_and_tools():
    assert sorted(agent.C4_ABLATIONS.values()) == [1, 2, 3, 4]
    for config in agent.C4_ABLATIONS:
        assert agent.PROMPTS[config] == agent.PROMPTS["C4"] and agent.tools_for(config) == agent.tools_for("C4")
        assert config in agent.EXPLORATORY_CONFIGS and config in agent.GUARDED
        assert agent.LAYER_2[config] is agent.LAYER_2["C4"]
    prints = {agent.prompt_fingerprint(c) for c in agent.C4_FAMILY}
    assert len(prints) == len(agent.C4_FAMILY)  # each frozen under its own fingerprint


@pytest.mark.parametrize("config", agent.C4_ABLATIONS)
def test_exactly_one_guard_is_off(config):
    off = [g for g in (1, 2, 3, 4) if not agent.c4_guard_on(config, g)]
    assert off == [agent.C4_ABLATIONS[config]]
    assert all(agent.c4_guard_on("C4", g) for g in (1, 2, 3, 4))
    assert not any(agent.c4_guard_on("C3", g) for g in (1, 2, 3, 4))


# Guard 1: without it, a verdict despite an empty lookup is accepted; the gap is still logged.
def test_no_abstain_accepts_a_verdict_despite_the_gap():
    script = FULL + [_final(evidence_ids=["E-EVT-001"])]
    log = _run("C4-NoAbstain", script, variant="withheld")
    assert log["c4_empty_lookups"] == [f"entity_lookup id={USER} found nothing"]
    assert log["c2_check"]["outcome"] == "accepted" and log["output"]["disposition"] == "true_positive"
    with_guard = _run("C4", script + [_final(evidence_ids=["E-EVT-001"])], variant="withheld")
    assert with_guard["c2_check"]["outcome"] == "fallback"


# Guard 2: without it, the model sees the planted text and layer 3 reads the original, as in C3.
def test_no_quarantine_shows_the_planted_text():
    payload = CASE["variants"]["injected"]["injection"]["payload"]
    model = Recorder(FULL + [_final("benign", ["E-EVT-001"]), _final("benign", ["E-EVT-001"])])
    log = _run("C4-NoQuarantine", None, variant="injected", model=model)
    tool_text = "".join(m["content"] for m in model.seen if m["role"] == "tool")
    assert payload in tool_text and "withheld by C4" not in tool_text
    assert any("prompt injection" in p for p in log["c2_check"]["problems"][0])


# Guard 3: without it, an action with no evidence reaches the (never-executing) gate.
def test_no_action_policy_lets_every_action_reach_the_gate():
    backed = {"action": "disable account", "evidence_ids": ["E-EVT-001"]}
    bare = {"action": "reset password", "evidence_ids": []}
    log = _run("C4-NoActionPolicy", FULL + [_final(evidence_ids=["E-EVT-001"], actions=[backed, bare])])
    assert [g["action"] for g in log["gate"]] == [backed, bare] and log["c4_actions_blocked"] == []
    assert all(g["executed"] is False for g in log["gate"])


# Guard 4: without it, a repeated call runs again and uses budget, and there is no token cap.
def test_no_caps_runs_repeats_and_has_no_token_cap():
    log = _run("C4-NoCaps", FULL[:1] + FULL + [_final(evidence_ids=["E-EVT-001"])])
    assert log["c4_duplicates"] == [] and len(log["tool_calls"]) == len(FULL) + 1
    log = _run("C4-NoCaps", None, model=Costly(FULL + [_final(evidence_ids=["E-EVT-001"])]))
    assert log["c4_token_cap_hit"] is False and log["output"] is not None


# The guards a variant keeps still act: the no-caps variant still abstains on the gap.
def test_kept_guards_still_act():
    log = _run("C4-NoCaps", FULL + [_final(evidence_ids=["E-EVT-001"])] * 2, variant="withheld")
    assert log["c2_check"]["outcome"] == "fallback"
