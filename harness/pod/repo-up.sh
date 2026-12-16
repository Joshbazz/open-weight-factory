#!/usr/bin/env bash
# repo-up.sh REPO BASE DIR: one more repo of a multi-repo ticket onto this pod (12-01), as root, after session-up.sh
# has made the builder. DIR holds REPO.git.tgz (the repo at BASE, branch `base`) and pydeps-<dep>.tgz for each private
# dependency of its suites. The bare repo goes to the builder's src/ (or BASE is fetched into the one there), and each
# of the repo's suites gets its venv in deps/REPO/<suite> as the factory's prep-deps makes it: the profile's install,
# then each private dependency. Run more than once, it adds only what is missing.
set -euo pipefail
REPO=$1; BASE=$2; DIR=$3; B=/home/builder
asb() { runuser -u builder -- env HOME=$B USER=builder LOGNAME=builder "$@"; }
X=$B/src/extra-$REPO-${BASE:0:12}
rm -rf "$X"; install -d -o builder -g builder "$X"
for f in "$DIR"/*.tgz; do tar -xzf "$f" -C "$X"; done
chown -R builder:builder "$X"
if [ ! -d "$B/src/$REPO.git" ]; then
  mv "$X/$REPO.git" "$B/src/$REPO.git"
else
  asb git -C "$B/src/$REPO.git" fetch -q "$X/$REPO.git" "base:refs/heads/base-${BASE:0:12}"
fi
asb git -C "$B/src/$REPO.git" rev-parse --verify -q "$BASE^{commit}"
T=$B/src/base-$REPO-${BASE:0:12}
[ -d "$T" ] || { asb git clone -q "$B/src/$REPO.git" "$T" && asb git -C "$T" checkout -q --detach "$BASE"; }
asb python3 - "$B" "$REPO" "$T" "$X" <<'PY'
import json, os, subprocess, sys
b, repo, tree, extra = sys.argv[1:5]
suites = json.load(open(f"{b}/tools/profiles.json"))[repo]["suites"]
py = subprocess.check_output([f"{b}/.local/bin/uv", "python", "find", "3.13"], text=True).strip()
for s in suites:
    venv, cwd = f"{b}/deps/{repo}/{s['name']}", os.path.join(tree, s["cwd"])
    if os.path.exists(f"{venv}/bin/python"):
        print(f"== deps {repo}/{s['name']}: there already"); continue
    pip = [f"{venv}/bin/pip", "install", "-q", "--disable-pip-version-check"]
    subprocess.check_call([py, "-m", "venv", venv])
    subprocess.check_call(pip + s["install"], cwd=cwd)
    for dep in s.get("private", []):
        subprocess.check_call(pip + [f"{extra}/{dep}"], cwd=cwd)
    print(f"== deps {repo}/{s['name']}: ready")
PY
echo "REPO UP $REPO ${BASE:0:12}"
