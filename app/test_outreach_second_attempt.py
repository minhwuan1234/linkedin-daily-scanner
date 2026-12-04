import unittest

from app.outreach_second_attempt import (
    SecondAttemptUnavailable,
    eligible_for_second_attempt,
    next_account_id,
    should_delete_after_second_check,
)


class SecondAttemptRulesTest(unittest.TestCase):
    def test_next_account_wraps_but_never_reuses_previous(self):
        self.assertEqual(next_account_id("03", ("01", "02", "03")), "01")
        with self.assertRaises(SecondAttemptUnavailable):
            next_account_id("01", ("01",))
        self.assertEqual(
            next_account_id("06", ("01", "02", "03", "04", "05"),
                            ("01", "02", "03", "04", "05", "06", "07")),
            "01",
        )

    def test_only_pending_first_invitation_is_eligible(self):
        self.assertTrue(eligible_for_second_attempt(
            first_connect_status="invitation_sent",
            first_acceptance_status="pending", second_attempt_exists=False,
        ))
        self.assertFalse(eligible_for_second_attempt(
            first_connect_status="invitation_sent",
            first_acceptance_status="accepted", second_attempt_exists=False,
        ))
        self.assertFalse(eligible_for_second_attempt(
            first_connect_status="invitation_sent",
            first_acceptance_status="pending", second_attempt_exists=True,
        ))

    def test_failed_second_check_never_causes_deletion(self):
        self.assertFalse(should_delete_after_second_check(
            second_connect_status="invitation_sent",
            second_acceptance_status="check_failed",
        ))
        self.assertTrue(should_delete_after_second_check(
            second_connect_status="invitation_sent",
            second_acceptance_status="pending",
        ))


if __name__ == "__main__":
    unittest.main()
