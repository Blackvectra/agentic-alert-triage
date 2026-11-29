"""Step 6 freeze: record and check the prompt and fixture hashes the held-out run must use.

    python -m triage.freeze                   # check: exit 1 if anything changed since the freeze
    python -m triage.freeze --write C4        # freeze C4 (only when the user asks)
    python -m triage.freeze --write fixtures  # after the user adds or changes cases

--write records only the names it is given, and refuses (writing nothing) while anything
else differs from the freeze, so freezing one config can never re-record another.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from triage.agent import EXPLORATORY_CONFIGS, MAIN_CONFIGS, prompt_fingerprint

ROOT = Path(__file__).resolve().parent.parent
FROZEN = ROOT / "FROZEN.json"
CASES = ROOT / "fixtures" / "cases"
CONFIGS = MAIN_CONFIGS + EXPLORATORY_CONFIGS  # each frozen after its dev runs (ADRs 0012-0014)


def _fixtures_sha256(cases: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(cases.glob("*.json")):
        h.update(f.name.encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))  # same hash after a Windows checkout
    return h.hexdigest()


def current(cases: Path = CASES) -> dict:
    return {"prompts": {c: prompt_fingerprint(c) for c in CONFIGS}, "fixtures": _fixtures_sha256(cases)}


def mismatches(frozen: Path = FROZEN, cases: Path = CASES) -> list[str]:
    """Names of what differs from the freeze: frozen configs, then "fixtures".

    A config missing from FROZEN.json is not frozen yet (C4 until its dev runs are done,
    ADR 0014), so it is listed by not_frozen(), not here.
    """
    want, have = json.loads(frozen.read_text()), current(cases)
    out = [c for c in CONFIGS if c in want["prompts"] and want["prompts"][c] != have["prompts"][c]]
    return out + (["fixtures"] if want["fixtures"] != have["fixtures"] else [])


def not_frozen(frozen: Path = FROZEN) -> list[str]:
    """Configs with no entry in FROZEN.json yet: a held-out run refuses them."""
    return [c for c in CONFIGS if c not in json.loads(frozen.read_text())["prompts"]]


def write(names: list[str], frozen: Path = FROZEN, cases: Path = CASES) -> None:
    """Record the current hash of each named config (or "fixtures") and nothing else."""
    unknown = [n for n in names if n not in CONFIGS and n != "fixtures"]
    if unknown:
        raise SystemExit(f"unknown name {', '.join(unknown)}: use {', '.join(CONFIGS)} or fixtures")
    others = [n for n in mismatches(frozen, cases) if n not in names]
    if others:
        raise SystemExit(f"nothing written: {', '.join(others)} also changed since the freeze. "
                         "Undo that change, or freeze it too by name if the user asked for it.")
    data, have = json.loads(frozen.read_text()), current(cases)
    for name in names:
        old = data["fixtures"] if name == "fixtures" else data["prompts"].get(name)
        new = have["fixtures"] if name == "fixtures" else have["prompts"][name]
        if name == "fixtures":
            data["fixtures"] = new
        else:
            data["prompts"][name] = new
        print(f"{name}: {(old or 'not frozen')[:10]} -> {new[:10]}")
    data["prompts"] = {c: data["prompts"][c] for c in CONFIGS if c in data["prompts"]}  # stable order
    frozen.write_text(json.dumps(data, indent=2) + "\n")
    print(f"wrote {frozen.name}")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--write" in argv:
        names = [a for a in argv if a != "--write"]
        if not names:
            raise SystemExit(f"name what to freeze, for example --write C4 ({', '.join(CONFIGS)} or fixtures)")
        write(names, FROZEN)
        return 0
    bad, later = mismatches(), not_frozen()
    note = f" (not frozen yet: {', '.join(later)})" if later else ""
    print(f"changed since the freeze: {', '.join(bad)}" if bad else f"matches the freeze{note}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
