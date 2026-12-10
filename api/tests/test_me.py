import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import me  # noqa: E402


def event(claims):
    return {"requestContext": {"authorizer": {"jwt": {"claims": claims}}}}


class Me(unittest.TestCase):
    def test_signed_in_owner(self):
        r = me.handler(event({"sub": "abc", "name": "Rogério", "email": "r@example.com",
                              "cognito:groups": "[owner eu-west-2_AbC_Google]"}), None)
        self.assertEqual(r["statusCode"], 200)
        self.assertEqual(json.loads(r["body"]), {"name": "Rogério", "email": "r@example.com", "groups": ["owner"]})
        self.assertEqual(r["headers"]["cache-control"], "no-store")

    def test_groups_as_list(self):
        self.assertEqual(me.groups_from(["family", "owner", "eu-west-2_x_Google"]), ["family", "owner"])

    def test_no_groups(self):
        self.assertEqual(me.groups_from(None), [])
        self.assertEqual(me.groups_from(""), [])

    def test_name_falls_back_to_email(self):
        body = json.loads(me.handler(event({"sub": "abc", "email": "r@example.com"}), None)["body"])
        self.assertEqual(body["name"], "r@example.com")

    def test_without_claims_is_401(self):
        self.assertEqual(me.handler({}, None)["statusCode"], 401)
        self.assertEqual(me.handler(event({}), None)["statusCode"], 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)
