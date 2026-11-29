"""Colab setup: always run the newest uploaded project zip, never a stale folder."""
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from triage.colab import unpack_latest_zip


def make_zip(path, commit, files, mtime):
    with zipfile.ZipFile(path, "w") as z:
        z.comment = commit.encode()   # git archive stores the commit id here
        for name, text in files.items():
            z.writestr(f"agentic-alert-triage/{name}", text)
    os.utime(path, (mtime, mtime))


def test_newest_zip_replaces_old_code_and_keeps_results(tmp_path):
    project = tmp_path / "agentic-alert-triage"
    (project / "runs").mkdir(parents=True)
    (project / "code.py").write_text("old")
    (project / "runs" / "logs.jsonl").write_text("results")
    make_zip(tmp_path / "agentic-alert-triage.zip", "aaa111", {"code.py": "older"}, 1000)
    make_zip(tmp_path / "agentic-alert-triage (1).zip", "bbb222", {"code.py": "new"}, 2000)  # Colab renames re-uploads

    commit = unpack_latest_zip(tmp_path)

    assert commit == "bbb222"
    assert (project / "code.py").read_text() == "new"
    assert (project / "runs" / "logs.jsonl").read_text() == "results"   # earlier runs survive


def test_no_zip_returns_none(tmp_path):
    assert unpack_latest_zip(tmp_path) is None


def test_clone_replaces_old_code_keeps_results_and_reports_commit(tmp_path):
    import subprocess

    from triage.colab import copy_clone_over_project

    clone = tmp_path / "clone"
    clone.mkdir()
    (clone / "code.py").write_text("new")
    git = ["git", "-C", str(clone), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(git[:3] + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "."], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "x"], check=True)
    head = subprocess.run(git[:3] + ["rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    project = tmp_path / "agentic-alert-triage"
    (project / "runs").mkdir(parents=True)
    (project / "code.py").write_text("old")
    (project / "runs" / "logs.jsonl").write_text("results")

    assert copy_clone_over_project(clone, project) == head
    assert (project / "code.py").read_text() == "new"
    assert (project / "runs" / "logs.jsonl").read_text() == "results"   # earlier runs survive
    assert not (project / ".git").exists()


def test_code_from_github_records_its_commit_like_the_zip_does(tmp_path):
    # The zip gets its commit written into triage/build.py by git archive. A clone copied
    # without .git must get it too, or every log line records code_commit "unknown".
    from triage.colab import copy_clone_over_project

    repo = Path(__file__).resolve().parent.parent
    clone = tmp_path / "clone"
    (clone / "triage").mkdir(parents=True)
    for name in ("triage/__init__.py", "triage/build.py", ".gitattributes"):
        shutil.copy(repo / name, clone / name)
    git = ["git", "-C", str(clone), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(git[:3] + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "."], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "x"], check=True)
    head = subprocess.run(git[:3] + ["rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    project = tmp_path / "agentic-alert-triage"
    copy_clone_over_project(clone, project)
    recorded = subprocess.run([sys.executable, "-c", "import triage.build as b; print(b.code_commit())"],
                              cwd=project, capture_output=True, text=True, check=True).stdout.strip()
    assert recorded == head


def test_the_run_folder_is_named_by_run_model_configs_and_commit():
    # The commit is in the name: rerunning the same code resumes its folder on Drive,
    # and new code starts a new folder, so runs of two versions of the code never mix.
    from triage.colab import run_folder_name

    commit = "733b41b" + "0" * 33
    assert run_folder_name("dev", "ollama:qwen3:32b", ("B", "C3", "C4"), commit) == "dev_ollama-qwen3-32b_BC3C4_733b41b"
    assert run_folder_name("heldout", "ollama:qwen3:32b", ("A", "B", "C"), commit) == "heldout_ollama-qwen3-32b_733b41b"
    assert run_folder_name("dry-run", "scripted-demo", ("B",), commit + "-dirty") == "dry-run_scripted-demo_B_733b41b-dirty"
    assert run_folder_name("dev", "scripted-demo", ("A", "B", "C"), "unknown") == "dev_scripted-demo_unknown"


def test_the_readme_opens_the_notebook_in_colab_from_main_of_the_repo_it_clones():
    import re
    root = Path(__file__).resolve().parent.parent
    link = re.search(r"https://colab\.research\.google\.com/github/([\w.-]+/[\w.-]+)/blob/main/(\S+\.ipynb)",
                     (root / "README.md").read_text(encoding="utf-8"))
    assert link, "README.md has no Open in Colab link"
    repo, notebook = link.groups()
    assert (root / notebook).is_file()
    # The notebook's setup step downloads the code from the same repo.
    assert f"https://github.com/{repo}" in (root / notebook).read_text(encoding="utf-8")
