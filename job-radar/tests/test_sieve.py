import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sieve import Verdict, classify  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def ad(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class RealAds(unittest.TestCase):
    """The four postings we analysed by hand. The sieve must agree with us."""

    def test_contact_centre_is_kept(self):
        self.assertEqual(classify(ad("contact_centre_2nd_line.txt")).verdict, Verdict.KEEP)

    def test_aws_systems_engineer_is_excluded(self):
        r = classify(ad("aws_systems_engineer_uc.txt"))
        self.assertEqual(r.verdict, Verdict.EXCLUDE)
        self.assertTrue(any("UK nationality" in x for x in r.reasons))
        self.assertTrue(any("security clearance" in x for x in r.reasons))

    def test_aws_cloud_support_is_kept(self):
        self.assertEqual(classify(ad("aws_cloud_support_engineer.txt")).verdict, Verdict.KEEP)

    def test_mhi_security_engineer_needs_a_check(self):
        r = classify(ad("mhi_security_engineer.txt"))
        self.assertEqual(r.verdict, Verdict.CHECK)
        self.assertTrue(any("background checks" in x for x in r.reasons))


class Traps(unittest.TestCase):
    """Words that look like blockers but are not, and blockers in disguise."""

    def test_sccm_and_scada_do_not_trigger_sc(self):
        r = classify("Experience with SCCM, SCADA and ServiceNow. Describe your approach.")
        self.assertEqual(r.verdict, Verdict.KEEP)

    def test_explicit_no_clearance_is_kept(self):
        self.assertEqual(classify("No security clearance required for this role.").verdict, Verdict.KEEP)
        self.assertEqual(classify("Security clearance is not required.").verdict, Verdict.KEEP)

    def test_active_sc_is_excluded(self):
        self.assertEqual(classify("Candidates must hold active SC.").verdict, Verdict.EXCLUDE)

    def test_sc_cleared_is_excluded(self):
        self.assertEqual(classify("You must be SC cleared or willing to undergo SC.").verdict, Verdict.EXCLUDE)

    def test_bpss_is_excluded(self):
        self.assertEqual(classify("Successful candidates will complete BPSS checks.").verdict, Verdict.EXCLUDE)

    def test_dv_is_excluded(self):
        self.assertEqual(classify("Role requires DV clearance.").verdict, Verdict.EXCLUDE)

    def test_five_years_residency_is_excluded(self):
        self.assertEqual(classify("You must have 5 years UK residency.").verdict, Verdict.EXCLUDE)
        self.assertEqual(classify("A checkable five-year employment history is needed.").verdict, Verdict.EXCLUDE)

    def test_british_citizen_is_excluded(self):
        self.assertEqual(classify("Applicants must be British citizens.").verdict, Verdict.EXCLUDE)

    def test_right_to_work_alone_is_kept(self):
        self.assertEqual(classify("You must have the right to work in the UK.").verdict, Verdict.KEEP)

    def test_wrong_title_full_of_aws_is_kept(self):
        text = (
            "Network Engineer. Design and run AWS networking: VPCs, Transit Gateway, "
            "Direct Connect, Route 53, all in Terraform. Troubleshoot routing and DNS."
        )
        self.assertEqual(classify(text).verdict, Verdict.KEEP)

    def test_every_decision_has_a_reason(self):
        for text in ["", "BPSS", "background checks apply"]:
            self.assertTrue(classify(text).reasons)


if __name__ == "__main__":
    unittest.main(verbosity=2)
