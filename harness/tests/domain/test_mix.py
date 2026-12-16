"""Choosing which tickets to run: a fixed mix over size and risk."""
import unittest

from openfactory.domain.mix import pick_mix, placed, thirds


def ticket(name, composite, commits=0, app="apps/a", merged="2026-11-10", **more):
    return {"ticket": name, "composite": composite, "hist_commits": commits, "app_list": [app], "merged": merged,
            "factory": "verified", "factory_tries": 1, "critical": 0, **more}


POOL = [ticket("S1", 10), ticket("S2", 12, app="apps/b"), ticket("S3", 14, ready=True, merged="2026-11-09"),
        ticket("M1", 50), ticket("M2", 55, critical=1), ticket("M3", 60, factory_tries=3),
        ticket("L1", 200, commits=900), ticket("L2", 210, factory="not-verified"), ticket("L3", 220)]


class WhereATicketIsPlaced(unittest.TestCase):
    def test_size_is_cut_at_the_pools_own_thirds(self):
        self.assertEqual(thirds([1, 2, 3, 4, 5, 6]), (3, 5))
        sizes = {t["ticket"]: t["size"] for t in placed(POOL)}
        self.assertEqual([sizes[n] for n in ("S1", "S3", "M1", "M3", "L1", "L3")], ["small", "small", "medium", "medium", "large", "large"])

    def test_risk_is_higher_for_each_of_four_reasons_and_says_which(self):
        risk = {t["ticket"]: (t["risk"], t["risk_because"]) for t in placed(POOL)}
        self.assertEqual(risk["S1"], ("lower", []))
        self.assertEqual(risk["M2"], ("higher", ["touches 1 critical file(s)"]))
        self.assertEqual(risk["M3"], ("higher", ["the factory needed 3 runs"]))
        self.assertEqual(risk["L1"], ("higher", ["its files changed 900 times in the year before"]))
        self.assertEqual(risk["L2"], ("higher", ["the factory merged it not-verified"]))


class TheMix(unittest.TestCase):
    def test_each_cell_gives_up_to_what_was_asked_and_a_short_cell_is_said(self):
        mix = pick_mix(POOL, per_cell=2)
        self.assertEqual(mix["cells"]["small / lower"], {"in_pool": 3, "taken": 2})
        self.assertEqual(mix["cells"]["medium / higher"], {"in_pool": 2, "taken": 2})
        self.assertEqual(mix["short"], ["small / higher", "medium / lower", "large / lower"])
        self.assertEqual(len(mix["chosen"]), 2 + 0 + 1 + 2 + 1 + 2)

    def test_a_ready_ticket_goes_first_and_then_another_app_before_a_second_from_the_same(self):
        chosen = [t["ticket"] for t in pick_mix(POOL, per_cell=2)["chosen"] if t["size"] == "small"]
        self.assertEqual(chosen, ["S3", "S2"], "S3 is ready; S2 is the other app; S1 shares S3's app")

    def test_the_same_pool_gives_the_same_mix(self):
        first = [t["ticket"] for t in pick_mix(POOL)["chosen"]]
        self.assertEqual(first, [t["ticket"] for t in pick_mix(list(reversed(POOL)))["chosen"]])

    def test_an_empty_pool_is_an_empty_mix(self):
        self.assertEqual(pick_mix([])["chosen"], [])


if __name__ == "__main__":
    unittest.main()
