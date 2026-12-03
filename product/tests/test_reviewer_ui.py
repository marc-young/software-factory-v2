"""Core tests for the UI reviewer agent definition (spec 014 US1, US4).

The checks shared with the ux lens come from tests.test_reviewer_ux.LensTests;
this module adds the ui lens's own checks.
"""

import sys

sys.dont_write_bytecode = True

import unittest

from tests.test_reviewer_ux import LensTests


class ReviewerUiTest(LensTests, unittest.TestCase):
    LENS = "ui"
    TIER = "small"

    def test_us4_6_ui_checks_with_screenshots(self):
        self.assert_states(
            "Take screenshots at desktop and phone widths.",
            "it matches the app's colors, type scale, spacing, radii and backgrounds",
            "it uses the existing styling system rather than one-off CSS, or hard-coded "
            "colors where a theme value exists",
            "alignment, rhythm, hierarchy, and no overflow at phone width",
            "readable contrast",
        )

    def test_fr002_changes_only_for_visible_inconsistency_or_breakage(self):
        self.assert_states(
            "Use CHANGES only for visible inconsistency or breakage in this change's scope."
        )

    def test_fr004_local_additions_hold_design_tokens_theme_and_components(self):
        self.assert_states(
            "The project's local additions for this reviewer hold where the design tokens, "
            "theme and shared components live."
        )


if __name__ == "__main__":
    unittest.main()
