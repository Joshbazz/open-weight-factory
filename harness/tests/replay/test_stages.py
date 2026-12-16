"""Each stage, given a saved run's inputs, produces what that run recorded."""
import json
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.pod_packet import PacketWriter
from openfactory.adapters.outbound.replay import MemoryNotes, ReplayBuilder, ReplayChecker, ReplayJudge
from openfactory.adapters.outbound.run_folder import RunFolder, assemble_json, gate_json, review_json, score_json
from openfactory.application.build import BUILD_LIMITS, build, outline_for, part_instructions
from openfactory.application.check import make_green
from openfactory.application.judge import judge
from openfactory.application.retry import retry
from openfactory.application.review import fix, review
from openfactory.domain.records import SessionRequest
from tests.support import WITH_A_RETRY, P, SAVED, TICKETS, a_job, as_saved, run_name, workspace


class TheBuildStageOnEverySavedRun(unittest.TestCase):
    """The new build stage, given each saved run's ticket and plan, with the pod replayed from that run's folder."""

    def test_each_part_is_sent_the_packet_the_old_code_sent(self):
        """Byte for byte: prompt.md, settings.json, ticket.md and meta.json of every build session."""
        for run in SAVED:
            store, ticket = RunFolder(run), TICKETS.ticket(run.parent.name)
            plan, repo = store.plan(), workspace(Path(tempfile.mkdtemp()))
            for part in plan.parts:
                with self.subTest(run=f"{run.parent.name}/{run.name}", part=part.id), tempfile.TemporaryDirectory() as tmp:
                    request = SessionRequest(f"{run_name(run)}-{part.id}", "build",
                                             part_instructions(plan, part, P, outline_for(ticket, part, repo, P)) + P.decisions, BUILD_LIMITS)
                    PacketWriter().write(request, ticket, Path(tmp))
                    saved = run / "parts" / part.id / "packet"
                    for name in ("prompt.md", "settings.json", "ticket.md", "meta.json"):
                        self.assertEqual((Path(tmp) / name).read_text(), (saved / name).read_text(), name)





