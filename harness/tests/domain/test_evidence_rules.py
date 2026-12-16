"""The audit rule for the evidence ledger, and the arithmetic of the two wall clocks."""
import unittest

from openfactory.domain.evidence import BEFORE_THE_RESTRUCTURE, audit, clocks, now_at, was_at


class TheAuditRule(unittest.TestCase):
    def test_a_file_retired_on_purpose_passes_only_with_its_recorded_version_in_git(self):
        class Gone:
            def is_dir(self, path):
                return False

            def exists(self, path):
                return False

            def in_history(self, paths, sha):
                return sha == "in-git"

        made = lambda sha: {"step": "S1", "root": "repo", "outputs": [{"path": "old/tool.py", "sha256": sha}]}
        retire = lambda *paths: {"step": "RETIRE", "root": "repo", "outputs": [], "removed": list(paths)}
        run = lambda *entries: audit(list(entries), {}, "/repo", Gone(), [], []).failures
        self.assertEqual(run(made("in-git")), 1, "gone, and no step says why")
        self.assertEqual(run(made("in-git"), retire("old/tool.py")), 0)
        self.assertEqual(run(made("in-git"), retire("old")), 0, "a retired folder covers what was in it")
        self.assertEqual(run(made("nowhere"), retire("old")), 1, "retired, but the recorded version is not in git")
        self.assertEqual(run(retire("old"), made("in-git")), 1, "a file made after the retirement is not covered by it")

    def test_a_changed_file_whose_recorded_version_is_nowhere_fails_the_audit(self):
        class Disk:
            def __init__(self, **now):
                self.now = now

            def is_dir(self, path):
                return False

            def exists(self, path):
                return path in self.now

            def sha256(self, path):
                return self.now[path]

            def in_history(self, paths, sha):
                return sha == "in-git"

        step = lambda name, sha, **more: {"step": name, "root": "repo", "outputs": [{"path": "a.txt", "sha256": sha, **more}]}
        run = lambda entries, **disk: audit(entries, {}, "/repo", Disk(**disk), [], [])
        self.assertEqual(run([step("S1", "aaa")], **{"a.txt": "aaa"}).failures, 0)
        self.assertEqual(run([step("S1", "aaa")]).failures, 1, "missing")
        self.assertEqual(run([step("S1", "aaa")], **{"a.txt": "bbb"}).failures, 1, "changed, and not in git")
        self.assertEqual(run([step("S1", "in-git")], **{"a.txt": "bbb"}).failures, 0, "edited since, recorded version in git")
        self.assertEqual(run([step("S1", "aaa"), step("S2", "bbb")], **{"a.txt": "bbb"}).failures, 0, "rewritten by a later step")
        self.assertIn("   changed since recorded, and the recorded version is not in git: a.txt", run([step("S1", "aaa")], **{"a.txt": "bbb"}).lines)


class TheTwoWallClocks(unittest.TestCase):
    def test_with_setup_and_without(self):
        saved = {"setup_start": 0, "rounds": {"T-1": {"round_start": 600, "round_end": 2400}}}
        self.assertEqual(clocks(saved, "T-1", now=9999), {"with_setup_min": 40.0, "without_setup_min": 30.0})
        self.assertEqual(clocks({"setup_start": 0, "rounds": {"T-1": {"round_start": 600}}}, "T-1", now=1200), {"with_setup_min": 20.0, "without_setup_min": 10.0})
        self.assertEqual(clocks({}, "T-1", now=5), {"with_setup_min": None, "without_setup_min": None})

    def test_the_two_clocks_are_minutes_to_one_decimal(self):
        self.assertEqual(clocks({"setup_start": 0, "rounds": {"T-1": {"round_start": 50, "round_end": 100}}}, "T-1", now=9999),
                         {"with_setup_min": 1.7, "without_setup_min": 0.8})
        self.assertEqual(clocks({"setup_start": 0, "end": 120}, None, now=9999), {"with_setup_min": 2.0, "without_setup_min": None})


class Disk:
    """The files the audit asks about: what is there with which hash, which are folders, and what git still has."""

    def __init__(self, here=None, folders=(), in_git=()):
        self.here, self.folders, self.in_git, self.asked = dict(here or {}), set(folders), set(in_git), []

    def is_dir(self, path):
        return path in self.folders

    def exists(self, path):
        return path in self.here

    def sha256(self, path):
        return self.here[path]

    def in_history(self, paths, sha):
        self.asked.append((list(paths), sha))
        return sha in self.in_git


def out(path, sha="recorded", **more):
    return {"path": path, **({"sha256": sha} if sha else {}), **more}


class TheAuditsTable(unittest.TestCase):
    """One line per step, counting each output once, in the column that says what became of it."""

    def test_each_output_is_counted_once_in_the_right_column(self):
        entries = [{"step": "S1", "root": "repo", "outputs": [
                        out("same.txt"), out("folder", None, dir=True), out("gone.txt"), out("no-hash.txt", None), out("changed.txt"),
                        out("edited.txt", "in-git"), out("rewritten.txt"), out("retired.txt", "in-git"), out("retired-folder/x", None, dir=True)]},
                   {"step": "S2", "root": "repo", "outputs": [out("rewritten.txt", "second")], "removed": ["retired.txt", "retired-folder/"]},
                   {"step": "S3", "root": "repo"}]
        disk = Disk({"same.txt": "recorded", "no-hash.txt": "x", "changed.txt": "other", "edited.txt": "other", "rewritten.txt": "second"},
                    folders=["folder"], in_git=["in-git"])
        report = audit(entries, {}, "/repo", disk, [], [])
        row = lambda step, outputs, ok, later, missing, changed: f"{step:10} {outputs:7} {ok:4} {later:15} {missing:7} {changed:7}"
        self.assertEqual(report.lines[0], f"{'step':10} {'outputs':>7} {'ok':>4} {'rewritten later':>15} {'missing':>7} {'changed':>7}")
        self.assertEqual([line for line in report.lines if line[:2] in ("S1", "S2", "S3")], [row("S1", 9, 2, 4, 2, 1), row("S2", 1, 1, 0, 0, 0), row("S3", 0, 0, 0, 0, 0)])
        self.assertEqual([line for line in report.lines if line.startswith("   ")],
                         ["   missing: gone.txt -> gone.txt", "   recorded without a hash: no-hash.txt",
                          "   changed since recorded, and the recorded version is not in git: changed.txt"])
        self.assertEqual(report.failures, 3)

    def test_a_bad_path_is_excused_only_by_a_fix_step_for_that_step(self):
        bad = {"step": "S1", "root": "repo", "outputs": [out("/somewhere/else.txt"), out("never-made.txt", None, missing=True)]}
        fix = lambda name: {"step": name, "root": "repo", "outputs": []}
        self.assertEqual(audit([bad], {}, "/repo", Disk(), [], []).failures, 2)
        fixed = audit([bad, fix("S1-fix")], {}, "/repo", Disk(), [], [])
        self.assertEqual((fixed.failures, fixed.lines[1]), (0, f"{'S1':10} {2:7} {0:4} {2:15} {0:7} {0:7}"))
        self.assertEqual(audit([bad, fix("S2-fix")], {}, "/repo", Disk(), [], []).failures, 2, "a fix for another step")
        good = {"step": "S1", "root": "repo", "outputs": [out("gone.txt")]}
        self.assertEqual(audit([good, fix("S1-fix")], {}, "/repo", Disk(), [], []).failures, 1, "a fix step does not excuse a good path that went missing")

    def test_a_step_cannot_retire_what_it_made_itself(self):
        both = {"step": "S1", "root": "repo", "outputs": [out("x.txt", "in-git")], "removed": ["x.txt"]}
        self.assertEqual(audit([both], {}, "/repo", Disk(in_git=["in-git"]), [], []).failures, 1)

    def test_git_is_asked_about_the_path_as_recorded_and_as_it_is_now(self):
        old = {"step": "S1", "outputs": [out("tools/x.py", "in-git")]}
        disk = Disk({"harness/tools/x.py": "edited"}, in_git=["in-git"])
        self.assertEqual(audit([old], {"tools": "harness/tools"}, "/repo", disk, [], []).failures, 0)
        self.assertEqual(disk.asked, [([BEFORE_THE_RESTRUCTURE + "tools/x.py", "harness/tools/x.py"], "in-git")])

    def test_a_record_folder_no_step_names_is_listed_and_the_sessions_are_named(self):
        entries = [{"step": "S1", "root": "repo", "outputs": [out("runs/records/S1/clock.json")]}, {"step": "S2", "root": "repo", "outputs": [out("runs/records/S2")]}]
        disk = Disk({"runs/records/S1/clock.json": "recorded", "runs/records/S2": "recorded"})
        report = audit(entries, {}, "/repo", disk, ["S1", "S2", "S9"], ["70-S39", "71-S40"])
        self.assertEqual([line for line in report.lines if line.startswith("record folder")], ["record folder named by no ledger entry: S9"])
        self.assertEqual(report.lines[-1], "sessions written up in runs/sessions/: 70-S39, 71-S40 | ledger steps: S1, S2")


class WhereARecordedPathIsToday(unittest.TestCase):
    MOVED = {"lab": "harness", "lab/bin": "archive/bin", "/gpu-lab": "infra"}

    def test_an_entry_made_since_the_restructure_means_what_it_says(self):
        self.assertEqual((now_at({"root": "repo"}, "lab/x.py", "/repo", self.MOVED), was_at({"root": "repo"}, "lab/x.py", "/repo")), ("lab/x.py", "lab/x.py"))

    def test_an_older_path_is_followed_to_where_it_moved_longest_match_first(self):
        at = lambda path: now_at({}, path, "/repo", self.MOVED)
        self.assertEqual(at("lab/bin/spans.py"), "archive/bin/spans.py")
        self.assertEqual(at("lab/bin"), "archive/bin")
        self.assertEqual(at("lab/binary.py"), "harness/binary.py")
        self.assertEqual(at("lab"), "harness")
        self.assertEqual(at("laboratory/x.py"), BEFORE_THE_RESTRUCTURE + "laboratory/x.py", "a name that only starts the same did not move")

    def test_an_older_absolute_path(self):
        at = lambda path: now_at({}, path, "/repo", self.MOVED)
        self.assertEqual(at("/repo/gpu-lab/notes.md"), "infra/notes.md")
        self.assertEqual(at("/repo/docs/notes.md"), "docs/notes.md")
        self.assertEqual(at("/elsewhere/notes.md"), "/elsewhere/notes.md")
        self.assertEqual(was_at({}, "/repo/docs/notes.md", "/repo"), "docs/notes.md")
        self.assertEqual(was_at({}, "docs/notes.md", "/repo"), BEFORE_THE_RESTRUCTURE + "docs/notes.md")
