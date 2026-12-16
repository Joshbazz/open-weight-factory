"""The run folder's own facts."""
import json
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.run_folder import RunFolder
from openfactory.domain.summary import summary_row, times_from


class WhichRunAFolderIs(unittest.TestCase):
    def folder(self, meta):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = RunFolder(Path(tmp.name) / "T-1322" / "D-5")
        run.out.mkdir(parents=True)
        (run.out / "meta.json").write_text(json.dumps(meta))
        return run

    def test_a_round_of_this_harness_is_named_by_its_folder_so_summary_has_a_row_for_it(self):
        """S40 and S41's rounds wrote no ticket into meta.json, and `summary` failed on both (found 2026-11-27)."""
        facts = self.folder({"assemble": {"parts": {}}, "validity": {"valid": True}}).facts()
        row = summary_row(facts["meta"], facts["measures"], facts["score"], facts["score2"], "m")
        self.assertEqual((row["ticket"], row["run"], row["valid"]), ("T-1322", "D-5", True))

    def test_the_builds_time_and_the_time_to_green_are_read_off_the_timeline(self):
        run = self.folder({"validity": {"valid": True}})
        lines = [{"t": 100.0, "stage": "stage.build", "phase": "start"}, {"t": 850.6, "stage": "stage.build", "phase": "end"},
                 {"t": 900.0, "stage": "stage.make_green", "phase": "end", "green": False},
                 {"t": 1400.2, "stage": "stage.make_green", "phase": "end", "green": True},
                 {"t": 2000.0, "stage": "stage.make_green", "phase": "end", "green": True}]
        (run.out / "timeline.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
        self.assertEqual((run.facts()["meta"]["build_s"], run.facts()["meta"]["wall_to_green_s"]), (751, 1300))

    def test_a_round_that_never_went_green_has_a_build_time_and_no_time_to_green(self):
        self.assertEqual(times_from([{"t": 1.0, "stage": "stage.build", "phase": "start"}, {"t": 61.0, "stage": "stage.build", "phase": "end"},
                                     {"t": 90.0, "stage": "stage.make_green", "phase": "end", "green": False}]), {"build_s": 60})
        self.assertEqual(times_from([]), {})

    def test_what_an_old_round_wrote_into_meta_json_still_stands(self):
        run = self.folder({"ticket": "T-9", "arm": "K", "rep": "factory", "build_s": 864})
        (run.out / "timeline.jsonl").write_text(json.dumps({"t": 1.0, "stage": "stage.build", "phase": "start"}) + "\n" + json.dumps({"t": 9.0, "stage": "stage.build", "phase": "end"}) + "\n")
        meta = run.facts()["meta"]
        self.assertEqual((meta["ticket"], meta["arm"], meta["rep"], meta["build_s"]), ("T-9", "K", "factory", 864))


if __name__ == "__main__":
    unittest.main()
