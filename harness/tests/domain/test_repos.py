"""A ticket that writes more than one repo: its repos, and its change as one diff with each repo's paths prefixed."""
import unittest

from openfactory.domain.records import RepoAt, Ticket
from openfactory.domain.repos import join_diffs, prefixed, split_diff

OPS = ("diff --git a/apps/x.py b/apps/x.py\nindex 1..2 100644\n--- a/apps/x.py\n+++ b/apps/x.py\n"
       "@@ -1 +1 @@\n-a\n+b\n")
AGENT = ("diff --git a/scripts/cli/f.py b/scripts/cli/f.py\nnew file mode 100644\nindex 0..3\n--- /dev/null\n"
         "+++ b/scripts/cli/f.py\n@@ -0,0 +1 @@\n+c\n")


def two_repo_ticket():
    return Ticket(id="T-1", repo="first-repo", base="b1", text="", suite="pipeline",
                  factory_head="h1", also=(RepoAt("agent-repo", "b2", "h2", "an-agent"),))


class TheReposOfATicket(unittest.TestCase):
    def test_a_one_repo_ticket_has_one_repo_and_is_not_multi(self):
        ticket = Ticket(id="T-0", repo="first-repo", base="b1", text="", suite="s", factory_head="h1")
        self.assertFalse(ticket.multi)
        self.assertEqual([(r.repo, r.base, r.factory_head, r.suite) for r in ticket.repos],
                         [("first-repo", "b1", "h1", "s")])

    def test_a_two_repo_ticket_lists_the_primary_first(self):
        ticket = two_repo_ticket()
        self.assertTrue(ticket.multi)
        self.assertEqual([r.repo for r in ticket.repos], ["first-repo", "agent-repo"])
        self.assertEqual(ticket.at("agent-repo").base, "b2")

    def test_only_gives_a_one_repo_ticket_for_each_repo(self):
        ticket = two_repo_ticket()
        agent = ticket.only("agent-repo")
        self.assertEqual((agent.repo, agent.base, agent.factory_head, agent.suite, agent.multi),
                         ("agent-repo", "b2", "h2", "an-agent", False))
        self.assertEqual(ticket.only("first-repo").base, "b1")


class OneDiffForSeveralRepos(unittest.TestCase):
    def test_prefixing_puts_the_repo_in_front_of_every_path(self):
        out = prefixed(AGENT, "agent-repo")
        self.assertIn("diff --git a/agent-repo/scripts/cli/f.py b/agent-repo/scripts/cli/f.py", out)
        self.assertIn("+++ b/agent-repo/scripts/cli/f.py", out)
        self.assertIn("--- /dev/null", out)

    def test_split_undoes_join(self):
        joined = join_diffs({"first-repo": OPS, "agent-repo": AGENT})
        self.assertEqual(split_diff(joined, ["first-repo", "agent-repo"]),
                         {"first-repo": OPS, "agent-repo": AGENT})

    def test_a_repo_with_no_change_splits_to_an_empty_diff(self):
        joined = join_diffs({"first-repo": OPS, "agent-repo": ""})
        self.assertEqual(split_diff(joined, ["first-repo", "agent-repo"]),
                         {"first-repo": OPS, "agent-repo": ""})

    def test_a_path_under_no_listed_repo_is_refused(self):
        with self.assertRaises(ValueError):
            split_diff(prefixed(OPS, "another-repo"), ["first-repo"])

    def test_a_repo_whose_name_starts_another_is_not_confused_with_it(self):
        joined = join_diffs({"first": OPS, "agent-repo": AGENT})
        self.assertEqual(split_diff(joined, ["first", "agent-repo"])["first"], OPS)

    def test_a_removed_line_that_looks_like_a_path_is_left_alone(self):
        tricky = OPS.replace("-a\n", "--- a/not/a/path\n")
        self.assertIn("\n--- a/not/a/path\n", prefixed(tricky, "agent-repo"))
        self.assertEqual(split_diff(prefixed(tricky, "r"), ["r"])["r"], tricky)


class APlanOfSeveralRepos(unittest.TestCase):
    def test_tidy_keeps_each_file_under_its_repo(self):
        from openfactory.domain.planning import tidy
        raw = {"shards": [{"id": "p1", "write_files": ["/r/root/work/agent-repo/scripts/f.py"],
                           "read_files": ["work/first-repo/apps/x.py"]},
                          {"id": "p2", "write_files": ["agent-repo/scripts/f.py"], "read_files": []}]}
        plan, overlap = tidy(raw, "first-repo", ["first-repo", "agent-repo"])
        self.assertEqual(plan["shards"][0]["write_files"], ["agent-repo/scripts/f.py"])
        self.assertEqual(plan["shards"][0]["read_files"], ["first-repo/apps/x.py"])
        self.assertEqual(overlap, ["agent-repo/scripts/f.py: p1 and p2"])
