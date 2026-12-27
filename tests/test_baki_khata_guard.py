# SPDX-License-Identifier: MIT
# Author: Abu Samet Ibna Haque
import json
import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from baki_khata_guard import audit_from_csv, mask_phone, normalize_phone, reminder_drafts

CUSTOMERS = """customer_id,name,phone,credit_limit,terms_days,last_promise_date,status
C01,Rahim Uddin,01711000001,5000,30,,active
C02,Fatema Begum,+8801811000002,3000,15,2026-12-20,active
C03,Karim Sheikh,01911000003,2000,30,,active
C04,Nasrin Akter,01611000004,10000,30,,active
"""
ENTRIES = """entry_id,customer_id,date,type,amount,memo_no,method,due_date
E01,C01,2026-11-01,credit,2400,M-101,,
E02,C01,2026-12-10,credit,1800,M-140,,
E03,C01,2026-12-15,payment,2400,,bkash,
E04,C02,2026-09-05,credit,4200,M-060,,
E05,C02,2026-10-01,payment,1000,,cash,
E06,C03,2026-12-20,credit,2600,M-155,,
E07,C04,2026-12-22,credit,1500,M-160,,
E08,C04,2026-12-24,payment,2000,,nagad,
"""
AS_OF = date(2026, 12, 27)


def run(customers=CUSTOMERS, entries=ENTRIES, **kwargs):
    return audit_from_csv(customers, entries, AS_OF, **kwargs)


def by_id(result):
    return {r.customer.customer_id: r for r in result.customers}


class TestAudit(unittest.TestCase):
    def test_fifo_clears_oldest_first(self):
        r = by_id(run())["C01"]
        self.assertEqual(r.outstanding, 1800)
        self.assertEqual(r.buckets["not_due"], 1800)
        self.assertEqual(r.verdict, "WITHIN_TERMS")
        self.assertEqual([oc.entry_id for oc in r.open_credits], ["E02"])

    def test_serious_overdue_over_limit_dormant_promise(self):
        r = by_id(run())["C02"]
        self.assertEqual(r.outstanding, 3200)
        self.assertEqual(r.verdict, "SERIOUS_OVERDUE")
        self.assertEqual(r.over_limit_by, 200)
        flags = " ".join(r.flags)
        self.assertIn("over credit limit", flags)
        self.assertIn("no activity", flags)
        self.assertIn("promised to pay", flags)

    def test_over_limit_within_terms(self):
        r = by_id(run())["C03"]
        self.assertEqual(r.verdict, "OVER_LIMIT")
        self.assertEqual(r.utilization_pct, 130.0)

    def test_overpayment_is_advance(self):
        r = by_id(run())["C04"]
        self.assertEqual(r.outstanding, 0)
        self.assertEqual(r.advance, 500)
        self.assertEqual(r.verdict, "ADVANCE_HELD")

    def test_summary_totals_and_estimate(self):
        s = run().summary
        self.assertEqual(s["total_outstanding"], 7600)
        self.assertEqual(s["buckets"]["over_90"], 3200)
        self.assertEqual(s["buckets"]["not_due"], 4400)
        self.assertEqual(s["expected_collectable_estimate"], 4400 + 800)
        self.assertEqual(s["provision_estimate"], 2400)
        self.assertEqual(s["serious_count"], 2)

    def test_queue_priority(self):
        queue = [r.customer.customer_id for r in run().queue]
        self.assertEqual(queue[0], "C02")
        self.assertIn("C03", queue)
        self.assertNotIn("C01", queue)

    def test_explicit_due_date_wins_over_terms(self):
        entries = ENTRIES.replace("E06,C03,2026-12-20,credit,2600,M-155,,",
                                  "E06,C03,2026-12-20,credit,2600,M-155,,2026-12-25")
        r = by_id(run(entries=entries))["C03"]
        self.assertEqual(r.buckets["1_30"], 2600)
        self.assertEqual(r.oldest_overdue_days, 2)

    def test_return_and_writeoff_settle(self):
        entries = ENTRIES + "E09,C03,2026-12-26,return,600,,,\nE10,C03,2026-12-26,writeoff,2000,,,\n"
        r = by_id(run(entries=entries))["C03"]
        self.assertEqual(r.outstanding, 0)
        self.assertEqual(r.verdict, "CLEAR")

    def test_duplicate_memo_flagged(self):
        entries = ENTRIES + "E09,C01,2026-12-21,credit,900,M-140,,\n"
        self.assertTrue(any("memo M-140" in i for i in run(entries=entries).issues))

    def test_unknown_customer_and_future_entry_excluded(self):
        entries = ENTRIES + "E09,C99,2026-12-21,credit,900,M-200,,\nE10,C01,2027-01-05,credit,900,M-201,,\n"
        result = run(entries=entries)
        self.assertEqual(result.summary["total_outstanding"], 7600)
        self.assertTrue(any("unknown customer" in i for i in result.issues))
        self.assertTrue(any("dated after" in i for i in result.issues))

    def test_duplicate_entry_id_ignored(self):
        entries = ENTRIES + "E01,C01,2026-11-01,credit,2400,M-999,,\n"
        result = run(entries=entries)
        self.assertEqual(result.summary["total_outstanding"], 7600)
        self.assertTrue(any("duplicate entry_id" in i for i in result.issues))

    def test_same_phone_two_customers_flagged(self):
        customers = CUSTOMERS + "C05,Rahim Bhai,8801711000001,1000,30,,active\n"
        self.assertTrue(any("same phone" in i for i in run(customers=customers).issues))

    def test_missing_phone_flagged(self):
        customers = CUSTOMERS.replace("01711000001", "")
        self.assertTrue(any("has no phone" in i for i in run(customers=customers).issues))

    def test_promise_kept_not_flagged(self):
        entries = ENTRIES + "E09,C02,2026-12-21,payment,100,,cash,\n"
        r = by_id(run(entries=entries))["C02"]
        self.assertNotIn("promised to pay", " ".join(r.flags))

    def test_custom_recovery_rates(self):
        s = run(recovery={"over_90": 0.0}).summary
        self.assertEqual(s["expected_collectable_estimate"], 4400)

    def test_phone_helpers(self):
        self.assertEqual(normalize_phone("+880 1711-000001"), "01711000001")
        self.assertEqual(normalize_phone("০১৭১১০০০০০১"), "01711000001")
        self.assertEqual(mask_phone("01711000001"), "017****001")

    def test_reminder_drafts_bilingual(self):
        r = by_id(run())["C02"]
        drafts = reminder_drafts(r, "Mayer Doa Store")
        self.assertIn("3,200", drafts["en"])
        self.assertIn("বাকি", drafts["bn"])
        self.assertNotIn("01811000002", drafts["en"] + drafts["bn"])


class TestCli(unittest.TestCase):
    root = Path(__file__).resolve().parents[1]

    def cli(self, *extra):
        return subprocess.run(
            [sys.executable, "-m", "baki_khata_guard", "audit",
             "--customers", "examples/customers.csv",
             "--entries", "examples/entries.csv",
             "--as-of", "2026-12-27", *extra],
            cwd=self.root, capture_output=True, text=True,
        )

    def test_text_output(self):
        proc = self.cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Outstanding: tk 8,800.00", proc.stdout)
        self.assertIn("SERIOUS_OVERDUE", proc.stdout)

    def test_json_output_masks_phones(self):
        proc = self.cli("--format", "json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["summary"]["total_outstanding"], 8800)
        self.assertNotIn("01711000001", proc.stdout)

    def test_csv_output(self):
        proc = self.cli("--format", "csv")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.startswith("customer_id,name,phone_masked"))

    def test_strict_exit_code(self):
        self.assertEqual(self.cli("--strict").returncode, 1)

    def test_missing_file_exit_code(self):
        proc = subprocess.run(
            [sys.executable, "-m", "baki_khata_guard", "audit",
             "--customers", "nope.csv", "--entries", "examples/entries.csv"],
            cwd=self.root, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
