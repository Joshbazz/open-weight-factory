#!/bin/sh
# make-repo.sh [DEST]
#
# The bookshelf sample as a git repo of its own, at DEST (default: $LAB_REPO, else ~/open-weight-factory-work/bookshelf).
# The harness builds every ticket in a git checkout, starting from a commit named in tickets/manifest.json. This
# makes that commit: one commit of the files in samples/bookshelf, with a fixed author, date and message, so its
# hash is the same on every machine. Prints the hash. If DEST is already a repo, prints its first commit's hash
# and changes nothing.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
dest=${1:-${LAB_REPO:-$HOME/open-weight-factory-work/bookshelf}}

if [ -e "$dest/.git" ]; then
  git -C "$dest" rev-list --max-parents=0 HEAD | tail -1
  exit 0
fi

mkdir -p "$dest"
cp -R "$here/bookshelf/." "$dest/"
find "$dest" -name __pycache__ -type d -prune -exec rm -rf {} +
find "$dest" -name .pytest_cache -type d -prune -exec rm -rf {} +
find "$dest" -type f -exec chmod 644 {} +

cd "$dest"
git init -q
git symbolic-ref HEAD refs/heads/main
git -c core.autocrlf=false -c core.excludesFile=/dev/null add -A
GIT_AUTHOR_NAME="open-weight-factory" GIT_AUTHOR_EMAIL="open-weight-factory@users.noreply.github.com" \
GIT_AUTHOR_DATE="2026-12-01T00:00:00+0000" \
GIT_COMMITTER_NAME="open-weight-factory" GIT_COMMITTER_EMAIL="open-weight-factory@users.noreply.github.com" \
GIT_COMMITTER_DATE="2026-12-01T00:00:00+0000" \
  git -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -q -m "bookshelf: the sample repo, as its tickets start from it"
git rev-parse HEAD
