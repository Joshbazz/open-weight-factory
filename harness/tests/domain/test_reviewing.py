"""How the review is shared out among reviewers."""
import unittest

from openfactory.domain.records import Plan, PlanPart, ReviewerShare
from openfactory.domain.reviewing import review_shares

PLAN = Plan((PlanPart("a", "money", ("app/money.py", "app/tests/test_money.py"), acceptance=("AC1 totals are sums",)),
             PlanPart("b", "orders", ("app/orders.py",), acceptance=("AC2 refunds are negative", "AC3 no order is counted twice"))))


class SharingOutTheReview(unittest.TestCase):
    def test_by_default_each_part_of_the_plan_has_one_reviewer_on_its_own_files_and_criteria(self):
        self.assertEqual(review_shares(PLAN), (
            ReviewerShare("a", "money", ("app/money.py", "app/tests/test_money.py"), ("AC1 totals are sums",)),
            ReviewerShare("b", "orders", ("app/orders.py",), ("AC2 refunds are negative", "AC3 no order is counted twice"))))

    def test_split_whole_is_one_reviewer_on_every_file_and_every_criterion(self):
        self.assertEqual(review_shares(PLAN, "whole"), (
            ReviewerShare("all", "the whole change", ("app/money.py", "app/tests/test_money.py", "app/orders.py"),
                          ("AC1 totals are sums", "AC2 refunds are negative", "AC3 no order is counted twice")),))

    def test_more_than_one_reviewer_on_each_share_are_numbered_from_the_second(self):
        self.assertEqual([share.id for share in review_shares(PLAN, "per-part", 3)], ["a", "a-2", "a-3", "b", "b-2", "b-3"])
        self.assertEqual([share.id for share in review_shares(PLAN, "whole", 2)], ["all", "all-2"])
        first, second = review_shares(PLAN, "per-part", 2)[:2]
        self.assertEqual((first.title, first.files, first.acceptance), (second.title, second.files, second.acceptance))

    def test_a_split_or_a_count_that_means_nothing_is_refused(self):
        with self.assertRaisesRegex(ValueError, "split per-part or whole; got 'by-file'"):
            review_shares(PLAN, "by-file")
        for none in (0, -1):
            with self.assertRaisesRegex(ValueError, "at least one reviewer on each share"):
                review_shares(PLAN, "per-part", none)
