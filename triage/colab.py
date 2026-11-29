"""Colab helpers. Standard library only."""
from __future__ import annotations

import zipfile
from pathlib import Path


def unpack_latest_zip(content_dir) -> str | None:
    """Unpack the newest agentic-alert-triage*.zip in content_dir over the project folder.

    Always unpacking means a new upload replaces old code even when the folder
    already exists (a reused Colab session once ran stale code). Files the zip
    does not contain, such as earlier results in runs/, are kept. Returns the
    commit id stored in the zip by git archive, or None if there is no zip.
    """
    zips = sorted(Path(content_dir).glob("agentic-alert-triage*.zip"), key=lambda p: p.stat().st_mtime)
    if not zips:
        return None
    with zipfile.ZipFile(zips[-1]) as z:
        z.extractall(content_dir)  # the zip holds one folder: agentic-alert-triage/
        return z.comment.decode() or "unknown"


def copy_clone_over_project(clone_dir, project_dir) -> str:
    """Copy a git clone over the project folder and return its commit id.

    The notebook clones the repo on the Colab machine, then calls this. Like
    unpack_latest_zip, files the clone does not have, such as runs/, are kept.
    It copies with git archive, as scripts/make_colab_zip.py does, so both ways
    give the same files: committed ones only, no .git, and the commit written
    into triage/build.py, which every run log records as code_commit.
    """
    import io
    import subprocess

    def git(*args: str) -> bytes:
        return subprocess.run(["git", "-C", str(clone_dir), *args], capture_output=True, check=True).stdout

    commit = git("rev-parse", "HEAD").decode().strip()
    with zipfile.ZipFile(io.BytesIO(git("archive", "--format=zip", "HEAD"))) as z:
        z.extractall(project_dir)
    return commit


def run_folder_name(run: str, model: str, configs, commit: str) -> str:
    """The run folder's name: the run, the model, the configs and the code's commit.

    With the commit in the name, rerunning the same code resumes the same folder (on Drive,
    after a disconnect), and new code starts a new folder, so runs of two versions of the
    code never share one. A,B,C, the main experiment, adds no configs part.
    """
    configs = tuple(configs)
    part = "" if configs == ("A", "B", "C") else "_" + "".join(configs)
    short = commit[:7] + ("-dirty" if commit.endswith("-dirty") else "")
    return f"{run}_{model.replace(':', '-')}{part}_{short}"
