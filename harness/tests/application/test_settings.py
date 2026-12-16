"""The settings of a round."""
import unittest

from openfactory.settings import RoundSettings
from tests.support import HARNESS


class TheSettingsOfARound(unittest.TestCase):
    def test_both_version_files_in_use_load(self):
        versions = HARNESS / "versions"
        for name in ("qwen3.8-27b.v1", "qwen3.8-27b.v2", "qwen3.8-27b.v3", "inkling-2-mini.v1", "inkling-2-mini.v1-two-up"):
            self.assertEqual(RoundSettings.from_version(versions / f"{name}.json"), RoundSettings(True, True, True, True, 1))

    def test_a_switch_for_a_feature_that_was_not_carried_over_is_refused(self):
        with self.assertRaisesRegex(ValueError, "LAB_SPEC"):
            RoundSettings.from_env({"LAB_SPEC": "1"})

    def test_how_the_review_is_shared_out_is_read_from_the_version_and_defaults_to_one_per_part(self):
        plain = RoundSettings.from_env({})
        self.assertEqual((plain.review_split, plain.reviewers_each), ("per-part", 1))
        chosen = RoundSettings.from_env({"LAB_REVIEW_SPLIT": "whole", "LAB_REVIEWERS_EACH": "3"})
        self.assertEqual((chosen.review_split, chosen.reviewers_each), ("whole", 3))

    def test_how_many_judges_is_read_from_the_version_and_defaults_to_one(self):
        self.assertEqual((RoundSettings.from_env({}).judges, RoundSettings.from_env({"LAB_JUDGES": "3"}).judges, RoundSettings().judges), (1, 3, 1))
        self.assertEqual((RoundSettings.from_env({}).judge, RoundSettings.from_env({"LAB_JUDGE": "another"}).judge), ("claude", "another"))

    def test_what_a_round_runs_with_when_nothing_says_otherwise_and_that_it_cannot_be_changed_midway(self):
        plain = RoundSettings()
        self.assertEqual((plain.review, plain.ci_at_gate, plain.ci_after_pass, plain.ci_retry, plain.max_retries), (True, True, True, True, 1))
        with self.assertRaises(Exception):
            plain.max_retries = 5

