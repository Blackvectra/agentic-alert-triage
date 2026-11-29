#!/usr/bin/env bash
# Restart the working branch from main after its PR merged (squash or merge commit),
# keeping any local commits that were not in the merged PR, then push it. No force-push
# needed. If it carried local commits over, it does not push: check those first.
# Usage: scripts/resync_after_merge.sh [branch]   (default: current branch)
set -euo pipefail
branch="${1:-$(git rev-parse --abbrev-ref HEAD)}"
git diff --quiet && git diff --cached --quiet || { echo "commit or stash changes first"; exit 1; }

git fetch -q origin main "$branch"
remote_tip="origin/$branch"
# Local commits the remote branch doesn't have yet (not part of the merged PR).
unpushed=$(git rev-list --reverse "$remote_tip..HEAD")

git checkout -q -B "$branch" origin/main
# Record the old remote tip as merged, so the next push is a fast-forward.
git merge -q --no-edit -s ours "$remote_tip" -m "Resync branch after merge"
for c in $unpushed; do git cherry-pick "$c" >/dev/null; done

carried=$(echo $unpushed | wc -w | tr -d ' ')
echo "Resynced $branch onto origin/main; re-applied $carried local commit(s)."
git log --oneline -5
if [ "$carried" -eq 0 ]; then
  # Nothing new to check: push now, so GitHub shows the branch restarted from main.
  git push -q -u origin "$branch"
  echo "pushed $branch"
else
  # The carried commits now sit on the merged code and have not been checked there.
  echo "not pushed: run python scripts/check.py, then git push"
fi
