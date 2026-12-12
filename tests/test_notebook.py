"""The agentic_triage notebook is the deliverable: it must run top to bottom.

The saved defaults are the real held-out run, so the test first switches the
settings cell to the fake model and a dry run (no model, GPU, network, key or Drive),
then fails on the first cell that raises. Output goes to the gitignored runs/.
"""
import re
from pathlib import Path

import nbformat
import pytest
from nbclient import NotebookClient
from nbclient.exceptions import CellExecutionError

NOTEBOOK = Path(__file__).resolve().parent.parent / "notebooks" / "agentic_triage.ipynb"


def _run(extra_settings: str):
    nb = nbformat.read(NOTEBOOK, as_version=4)
    settings = next(c for c in nb.cells if c.cell_type == "code" and "MODEL = " in c.source)
    settings.source += '\nMODEL, RUN, SAVE_TO_DRIVE = "scripted-demo", "dry-run", False\n' + extra_settings
    # Raises CellExecutionError, naming the failing cell, if any cell errors.
    NotebookClient(nb, timeout=180, kernel_name="python3",
                   resources={"metadata": {"path": str(NOTEBOOK.parent)}}).execute()
    return nb


def test_agentic_triage_notebook_runs_without_errors():
    nb = _run("")
    printed = "".join(o.get("text", "") for c in nb.cells if c.cell_type == "code" for o in c.get("outputs", []))
    # Step 1 names the run folder by run, model, configs and commit; step 7 lists what is in it.
    folder = re.search(r"results go to: (.*[/\\]runs[/\\]dry-run_scripted-demo(_[A-Z0-9]+)?_[0-9a-f]{7}(-dirty)?)\n",
                       printed)
    assert folder, printed[:800]
    assert f"files in {folder.group(1)}" in printed and "logs.jsonl" in printed


def test_a_configs_typo_stops_the_notebook_at_setup_before_the_model_download():
    with pytest.raises(CellExecutionError) as err:
        _run('CONFIGS = "B,C5"\n')
    assert "unknown config(s) C5" in str(err.value)
    assert "check_model_name(MODEL)" in str(err.value)   # the failing cell is the setup step


def test_a_held_out_run_that_is_not_ready_stops_the_notebook_at_setup():
    # Locally the settings cell and the setup step share one triage.run module, so making the
    # commit unknown here shows the setup step runs the held-out check before the model download.
    with pytest.raises(CellExecutionError) as err:
        _run('RUN = "heldout"\nimport triage.run\ntriage.run.code_commit = lambda: "unknown"\n')
    assert "held-out run refused" in str(err.value)
    assert "check_model_name(MODEL)" in str(err.value)


def test_a_run_typo_stops_the_notebook_at_setup_before_the_model_download():
    with pytest.raises(CellExecutionError) as err:
        _run('RUN = "Dev"\n')
    assert "unknown RUN 'Dev'" in str(err.value)
    assert "check_model_name(MODEL)" in str(err.value)
