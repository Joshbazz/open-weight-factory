"""A whole round, replayed from a saved run, writes the run folder that run wrote."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from openfactory.adapters.outbound.pod_packet import PacketWriter
from openfactory.adapters.outbound.pod_ssh import PodBuilder
from openfactory.adapters.outbound.replay import ReplayBuilder, ReplayChecker, ReplayJudge
from openfactory.adapters.outbound.run_folder import RunFolder
from openfactory.application.job import Ports
from openfactory.application.round import run_round
from openfactory.settings import RoundSettings
from tests.support import FakePod, OLD_LABELS, P, RUNS, SAVED, TICKETS, as_saved, run_name, workspace


class AWholeRoundOnEverySavedRun(unittest.TestCase):
    """run_round(), start to finish, on each saved run: the pod, the suite, CI and the judge are replayed from the
    run's folder, the round writes a new run folder, and the two folders are compared file by file."""

    GATE_KEYS = ("before", "repaired", "contract_mismatches", "fit_misfits", "after", "not_repaired")

    def test_the_round_writes_the_run_folder_the_old_code_wrote(self):
        for run in SAVED:
            with self.subTest(run=f"{run.parent.name}/{run.name}"), tempfile.TemporaryDirectory() as tmp:
                old, new, ticket = RunFolder(run), RunFolder(Path(tmp) / "run"), TICKETS.ticket(run.parent.name)
                env, meta = json.loads((old.out / "env.json").read_text())["env"], json.loads((old.out / "meta.json").read_text())
                tests, repo = ReplayChecker(old), workspace(Path(tmp) / "work")
                # the fit checks are the real ones: the round reads the tree it has just joined
                ports = Ports(ReplayBuilder(old), tests, ReplayJudge(old), repo, new, new, P)
                try:
                    outcome = run_round(ticket, replace(old.plan(), source=(old.out / "plan.json").read_text()), ports,
                                        RoundSettings.from_env(env), run_name(run))
                finally:
                    repo.close()

                read = lambda folder, name: json.loads((folder.out / name).read_text())
                was = read(old, "ready.json")
                was["post"] = OLD_LABELS.get(was["post"], was["post"])
                self.assertEqual(read(new, "ready.json"), was)
                self.assertEqual(outcome.label, was["post"])
                self.assertEqual(tests.suites, [], "the old code ran the suite more often than the round did")

                written = sorted(p.name for p in new.out.iterdir())
                for name in written:
                    if name.endswith((".diff", ".md")) or name == "plan.json":
                        self.assertEqual((new.out / name).read_text(), (old.out / name).read_text(), name)
                    elif name.startswith("score"):
                        self.assertEqual(read(new, name), read(old, name), name)
                    elif name.startswith("gate"):
                        self.assertEqual(as_saved(read(new, name)), {k: v for k, v in read(old, name).items() if k in self.GATE_KEYS}, name)
                for name in ("change.diff", "report.md", "plan.json", "score.json", "gate.json", "subverify.json", "ready.json"):
                    self.assertIn(name, written)
                for name in ("change-2.diff", "score-2.json", "meta-2.json", "change-before-partfix.diff", "gate-before-partfix.json",
                             "change-2.attempt1.diff", "change-2.attempt2.diff", "gate-2.json"):
                    self.assertEqual(name in written, (old.out / name).exists(), name)

                mine, saved = read(new, "meta.json"), meta
                self.assertEqual(mine["assemble"], saved["assemble"])
                self.assertEqual((mine["interface_misfits"], mine["fit_misfits"]), (saved["interface_misfits"], saved["fit_misfits"]))
                self.assertEqual(mine["subverify"], {k: saved["subverify"][k] for k in ("per_part", "kept")})
                self.assertEqual({k: v for k, v in mine["partfix"].items() if k != "session"},
                                 {k: v for k, v in saved["partfix"].items() if k != "session"})
                if "meta-2.json" in written:
                    mine, saved = read(new, "meta-2.json"), read(old, "meta-2.json")
                    self.assertEqual([{k: a[k] for k in ("dir", "changed", "red", "why")} for a in mine["attempts"]],
                                     [{k: a[k] for k in ("dir", "changed", "red", "why")} for a in saved["attempts"]])
                    self.assertEqual({k: mine.get(k) for k in ("findings_sent", "unchanged", "guard", "retry_number")},
                                     {k: saved.get(k) for k in ("findings_sent", "unchanged", "guard", "retry_number")})
                # the build notes, entry for entry, in order
                entries = lambda folder: [{k: v for k, v in e.items() if k not in ("seq", "at", "rev")} for e in folder.entries()]
                self.assertEqual(entries(new), entries(old))


