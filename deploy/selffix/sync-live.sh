#!/usr/bin/env bash
# PC side of the self-fix pipeline. Run from Git Bash in E:\Luna:
#   deploy/selffix/sync-live.sh            snapshot + push luna-live (what's deployed must match it)
#   deploy/selffix/sync-live.sh --deploy   ...then build it on the server (health check + auto rollback)
#
# 1. Pulls fixes Luna's self-fix worker deployed on the server (server's luna-live) into your working
#    files, so your next deploy doesn't undo them.
# 2. Snapshots your working files (tracked + new files under server/, tests/, docs/, deploy/, scripts/,
#    interfaces/) as a commit on the local luna-live branch, without touching your current branch,
#    index or files.
# 3. Pushes luna-live to the server (user@my-server:/srv/luna/selffix/luna.git).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
REMOTE=server
BR=luna-live
git remote get-url "$REMOTE" >/dev/null 2>&1 ||
  git remote add "$REMOTE" user@my-server:/srv/luna/selffix/luna.git

git fetch -q "$REMOTE" "+$BR:refs/remotes/$REMOTE/$BR"
LOCAL=$(git rev-parse -q --verify "refs/heads/$BR" || true)
THEIRS=$(git rev-parse "refs/remotes/$REMOTE/$BR")
if [ -n "$LOCAL" ] && ! git merge-base --is-ancestor "$THEIRS" "$LOCAL"; then
  BASE=$(git merge-base "$LOCAL" "$THEIRS")
  echo "The server has fixes you don't have yet:"
  git log --oneline "$BASE..$THEIRS"
  PATCH=$(mktemp)
  git diff "$BASE" "$THEIRS" -- server tests > "$PATCH"
  if ! git apply --check "$PATCH" 2>/dev/null; then
    echo "They don't apply cleanly to your working files. Apply by hand:"
    echo "  git diff $BASE $THEIRS -- server tests | git apply --3way"
    rm -f "$PATCH"; exit 1
  fi
  git apply "$PATCH" && rm -f "$PATCH"
  echo "Applied them to your working files."
  LOCAL=$THEIRS
  git update-ref "refs/heads/$BR" "$THEIRS"
fi
PARENT=${LOCAL:-$THEIRS}

IDX=$(mktemp -u)
trap 'rm -f "$IDX"' EXIT
export GIT_INDEX_FILE="$IDX"
git read-tree HEAD
git add -u
git ls-files -z --others --exclude-standard -- server tests docs deploy scripts interfaces .github |
  git update-index --add -z --stdin
TREE=$(git write-tree)
unset GIT_INDEX_FILE

if [ "$TREE" = "$(git rev-parse "$PARENT^{tree}")" ]; then
  echo "luna-live already matches your working files ($(git rev-parse --short "$PARENT"))."
  NEW=$PARENT
else
  NEW=$(git commit-tree "$TREE" -p "$PARENT" -m "Snapshot of E:\\Luna deployed $(date +%Y-%m-%d\ %H:%M)")
  git update-ref "refs/heads/$BR" "$NEW"
  echo "luna-live -> $(git rev-parse --short "$NEW")"
  git diff --stat "$PARENT" "$NEW" | tail -1
fi
git push -q "$REMOTE" "$BR:$BR"
echo "Pushed to the server."

if [ "${1:-}" = "--deploy" ]; then
  ssh user@my-server 'python3 /srv/luna/selffix/bin/fixer.py deploy luna-live'
fi
