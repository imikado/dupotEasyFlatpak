"""Regression tests for bug B3: "Update all" must not undo pinned downgrades.

Pure logic of `domain.UseCase.build_update_plan` (no GTK, no I/O).
"""
import unittest
from types import SimpleNamespace

from tests.base import setup_test_data

setup_test_data()

from domain.UseCase.build_update_plan import (  # noqa: E402
    build_update_plan,
    should_unpin_after_update,
)


def _item(app_id):
    return SimpleNamespace(app_id=app_id)


class BuildUpdatePlanTest(unittest.TestCase):
    def test_no_pinned_app_means_global_update(self):
        items = [_item("a.A"), _item("b.B")]
        plan = build_update_plan(items, [])
        self.assertTrue(plan.global_update)
        self.assertEqual(plan.items, items)
        self.assertEqual(plan.skipped_pinned, [])

    def test_none_pinned_ids_is_tolerated(self):
        plan = build_update_plan([_item("a.A")], None)
        self.assertTrue(plan.global_update)

    def test_pinned_app_forces_individual_updates(self):
        a, b, c = _item("a.A"), _item("b.B"), _item("c.C")
        plan = build_update_plan([a, b, c], ["b.B"])
        self.assertFalse(plan.global_update)
        self.assertEqual(plan.items, [a, c])
        self.assertEqual(plan.skipped_pinned, [b])

    def test_pinned_items_are_excluded_from_individual_updates(self):
        a, b = _item("a.A"), _item("b.B")
        plan = build_update_plan([a, b], ["a.A", "b.B"])
        self.assertFalse(plan.global_update)
        self.assertEqual(plan.items, [])
        self.assertEqual(plan.skipped_pinned, [a, b])

    def test_pin_without_matching_item_stays_global(self):
        # The pinned app has no pending update: nothing to protect.
        items = [_item("a.A")]
        plan = build_update_plan(items, ["z.Z"])
        self.assertTrue(plan.global_update)
        self.assertEqual(plan.items, items)
        self.assertEqual(plan.skipped_pinned, [])

    def test_empty_items(self):
        plan = build_update_plan([], ["a.A"])
        self.assertTrue(plan.global_update)
        self.assertEqual(plan.items, [])


class ShouldUnpinAfterUpdateTest(unittest.TestCase):
    def test_pinned_and_success(self):
        self.assertTrue(should_unpin_after_update("a.A", 0, ["a.A"]))

    def test_pinned_and_failure(self):
        self.assertFalse(should_unpin_after_update("a.A", 1, ["a.A"]))
        self.assertFalse(should_unpin_after_update("a.A", -1, ["a.A"]))

    def test_not_pinned(self):
        self.assertFalse(should_unpin_after_update("a.A", 0, ["b.B"]))
        self.assertFalse(should_unpin_after_update("a.A", 0, []))
        self.assertFalse(should_unpin_after_update("a.A", 0, None))

    def test_unknown_returncode(self):
        self.assertFalse(should_unpin_after_update("a.A", None, ["a.A"]))


if __name__ == "__main__":
    unittest.main()
