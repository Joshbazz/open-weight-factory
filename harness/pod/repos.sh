# repos.sh: sourced. The repos a run writes, from its meta.json (12-01). "repos": [[name, base], ...] for a ticket of
# several repos; with none, the one repo the pod was set up for (session-up.sh keeps its name in
# /home/builder/tools/repo-name; LAB_ONE_REPO says otherwise) at "base". A one-repo run's
# out/change.diff is unchanged; a multi-repo run's has each repo's name in front of its paths (git's own prefixes,
# no rename detection, so every path line carries the prefix) and is split back into repos on the laptop.
one_repo() { echo "${LAB_ONE_REPO:-$(cat /home/builder/tools/repo-name 2>/dev/null)}"; }
repos_of() { python3 -c "
import json, sys
m = json.load(open(sys.argv[1]))
if not m.get('repos') and not sys.argv[2]:
    sys.exit('repos.sh: no repo name: /home/builder/tools/repo-name is missing and LAB_ONE_REPO is not set')
for name, base in (m.get('repos') or [[sys.argv[2], m['base']]]):
    print(name, base)" "$1" "$(one_repo)"; }
is_multi() { python3 -c "import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get('repos') else 1)" "$1"; }
# An edit tool event that names a file under any of the run's repos.
repos_pattern() { repos_of "$1" | awk '{printf "%s%s", (NR>1?"|":""), $1}' | sed 's/.*/\/(&)\//'; }
# collect_change META WORK OUT: out/change.diff (against each base), out/delta.diff (against HEAD) and out/status.txt.
collect_change() {
  local meta=$1 work=$2 out=$3 name base w
  if ! is_multi "$meta"; then
    read -r name base < <(repos_of "$meta"); w=$work/$name
    git -C "$w" add -A -N
    git -C "$w" diff --binary "$base" > "$out/change.diff"
    git -C "$w" diff --binary HEAD > "$out/delta.diff"
    git -C "$w" status --porcelain > "$out/status.txt"
    git -C "$w" reset -q
    return
  fi
  : > "$out/change.diff"; : > "$out/delta.diff"; : > "$out/status.txt"
  while read -r name base; do
    w=$work/$name
    git -C "$w" add -A -N
    git -C "$w" diff --binary --no-renames --src-prefix="a/$name/" --dst-prefix="b/$name/" "$base" >> "$out/change.diff"
    git -C "$w" diff --binary --no-renames --src-prefix="a/$name/" --dst-prefix="b/$name/" HEAD >> "$out/delta.diff"
    git -C "$w" status --porcelain | sed "s,^\(...\),\1$name/," >> "$out/status.txt"
    git -C "$w" reset -q
  done < <(repos_of "$meta")
}
# apply_start META WORK DIFF: the start diff into each repo's work folder; for several repos each one takes its own
# files (a/<repo>/... -> -p2).
apply_start() {
  local meta=$1 work=$2 diff=$3 name base part
  if ! is_multi "$meta"; then
    read -r name base < <(repos_of "$meta"); git -C "$work/$name" apply --binary "$diff"; return
  fi
  while read -r name base; do
    part=$(mktemp)
    awk -v r="$name" '/^diff --git /{keep = index($3, "a/" r "/") == 1} keep' "$diff" > "$part"
    [ -s "$part" ] && git -C "$work/$name" apply --binary -p2 "$part"
    rm -f "$part"
  done < <(repos_of "$meta")
}
