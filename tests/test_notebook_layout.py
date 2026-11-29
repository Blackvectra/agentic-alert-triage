"""The notebook file keeps one saved layout, so a diff shows only the lines that changed.

Some editors save a cell's source as one long string, re-indent the JSON, or keep the run
outputs (old results, anything printed). Each makes a diff of the whole file, and outputs put
results in the repo that belong in the run folder.
"""
import json
from pathlib import Path

import nbformat
import pytest

NOTEBOOK = Path(__file__).resolve().parent.parent / "notebooks" / "agentic_triage.ipynb"


def layout_problems(text: str) -> list[str]:
    """What differs from the saved layout; an empty list means none."""
    nb = json.loads(text)
    problems = []
    if json.dumps(nb, indent=1, ensure_ascii=False) + "\n" != text:
        problems.append("not saved as json.dumps(nb, indent=1, ensure_ascii=False) plus a newline")
    for i, cell in enumerate(nb["cells"]):
        src = cell["source"]
        one_per_item = isinstance(src, list) and all(
            "\n" not in line[:-1] and (line.endswith("\n") or k == len(src) - 1) for k, line in enumerate(src))
        if not one_per_item:
            problems.append(f"cell {i}: source is not one line per list item")
        if cell["cell_type"] == "code" and (cell.get("outputs") or cell.get("execution_count") is not None):
            problems.append(f"cell {i}: saved outputs or run counter")
    return problems


def test_the_notebook_keeps_its_one_saved_layout():
    text = NOTEBOOK.read_text(encoding="utf-8")
    nbformat.validate(nbformat.reads(text, as_version=4))
    assert layout_problems(text) == []


def _code_cell(nb):
    return next(i for i, c in enumerate(nb["cells"]) if c["cell_type"] == "code" and len(c["source"]) > 1)


@pytest.mark.parametrize("change, says", [
    (lambda nb, i: nb["cells"][i].update(source="".join(nb["cells"][i]["source"])), "not one line per list item"),
    (lambda nb, i: nb["cells"][i]["source"].__setitem__(0, nb["cells"][i]["source"][0] + "x = 1\n"),
     "not one line per list item"),
    (lambda nb, i: nb["cells"][i].update(outputs=[{"output_type": "stream", "name": "stdout", "text": ["hi\n"]}]),
     "saved outputs"),
    (lambda nb, i: nb["cells"][i].update(execution_count=3), "saved outputs"),
])
def test_the_layout_check_catches_each_kind_of_drift(change, says):
    nb = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    i = _code_cell(nb)
    change(nb, i)
    assert any(f"cell {i}: " in p and says in p for p in layout_problems(json.dumps(nb, indent=1, ensure_ascii=False) + "\n"))


def test_the_layout_check_catches_other_json_formatting():
    nb = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    assert layout_problems(json.dumps(nb, indent=2) + "\n") == [
        "not saved as json.dumps(nb, indent=1, ensure_ascii=False) plus a newline"]
