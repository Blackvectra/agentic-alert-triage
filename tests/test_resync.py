"""scripts/resync_after_merge.sh, run against a throwaway origin (a bare repo in a temp folder)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "resync_after_merge.sh"
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="bash script")

# Leave the machine's git settings (signing, hooks, names) out of these throwaway repos.
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
       "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.org",
       "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.org"}


def git(cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, name):
    (repo / name).write_text(name)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", name)


def merged_pr(tmp_path, how="merge"):
    """An origin whose branch "work" was merged into main by a PR, and a clone still on "work".

    how: "merge" (a merge commit, as this repo's PRs since #24) or "squash".
    """
    origin, me, github = tmp_path / "origin.git", tmp_path / "me", tmp_path / "github"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", "-q", str(origin), str(me))
    commit(me, "start")
    git(me, "push", "-q", "origin", "HEAD:main")
    git(me, "checkout", "-q", "-b", "work")
    commit(me, "feature")
    git(me, "push", "-q", "-u", "origin", "work")
    git(tmp_path, "clone", "-q", str(origin), str(github))   # GitHub's side merges the PR
    if how == "merge":
        git(github, "merge", "-q", "--no-ff", "origin/work", "-m", "Merge pull request")
    else:
        git(github, "merge", "-q", "--squash", "origin/work")
        git(github, "commit", "-q", "-m", "Squashed pull request")
    git(github, "push", "-q", "origin", "main")
    return origin, me


def run_script(repo):
    return subprocess.run(["bash", str(SCRIPT)], cwd=repo, env=ENV, check=True, capture_output=True, text=True).stdout


@pytest.mark.parametrize("how", ["merge", "squash"])
def test_resync_pushes_the_branch_when_it_carried_no_local_commits(tmp_path, how):
    origin, me = merged_pr(tmp_path, how)
    out = run_script(me)
    assert "pushed work" in out
    remote = git(origin, "rev-parse", "work")
    assert remote == git(me, "rev-parse", "HEAD")
    git(origin, "merge-base", "--is-ancestor", "main", "work")   # the branch now holds the merged main


def test_resync_holds_back_the_push_when_it_carried_a_local_commit(tmp_path):
    origin, me = merged_pr(tmp_path)
    before = git(origin, "rev-parse", "work")
    commit(me, "not pushed yet")
    out = run_script(me)
    assert "python scripts/check.py, then git push" in out
    assert git(origin, "rev-parse", "work") == before   # nothing pushed
    assert (me / "not pushed yet").exists()             # the local commit was carried over
