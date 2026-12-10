import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import presignup  # noqa: E402

ALLOWED = {"owner@example.com"}


def event(source="PreSignUp_ExternalProvider", email="owner@example.com"):
    return {"triggerSource": source, "request": {"userAttributes": {"email": email}}}


class PreSignUp(unittest.TestCase):
    def test_invited_google_account_is_accepted(self):
        ev = event()
        self.assertIs(presignup.decide(ev, ALLOWED), ev)

    def test_email_match_ignores_case_and_spaces(self):
        presignup.decide(event(email="  Owner@Example.COM "), ALLOWED)

    def test_other_google_account_is_refused(self):
        with self.assertRaisesRegex(Exception, "not invited"):
            presignup.decide(event(email="stranger@example.com"), ALLOWED)

    def test_missing_email_is_refused(self):
        with self.assertRaises(Exception):
            presignup.decide(event(email=""), ALLOWED)

    def test_password_sign_up_is_refused(self):
        with self.assertRaisesRegex(Exception, "only possible with Google"):
            presignup.decide(event(source="PreSignUp_SignUp"), ALLOWED)

    def test_admin_created_user_is_refused(self):
        with self.assertRaises(Exception):
            presignup.decide(event(source="PreSignUp_AdminCreateUser"), ALLOWED)

    def test_allow_list_is_read_once_and_normalised(self):
        calls = []

        class FakeSSM:
            def get_parameter(self, Name):
                calls.append(Name)
                return {"Parameter": {"Value": " A@x.com, b@Y.com ,,"}}

        presignup._cache.clear()
        import os
        os.environ["ALLOWLIST_PARAM"] = "/test/allow"
        self.assertEqual(presignup.allowed_emails(FakeSSM()), {"a@x.com", "b@y.com"})
        presignup.allowed_emails(FakeSSM())
        self.assertEqual(calls, ["/test/allow"])
        presignup._cache.clear()


if __name__ == "__main__":
    unittest.main(verbosity=2)
