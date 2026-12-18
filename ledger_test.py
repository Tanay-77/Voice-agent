import json
from pathlib import Path
import tempfile
import unittest

from ledger import Ledger


class LedgerTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.hisab_path = self.root / "hisab.json"
        self.customers_path = self.root / "customers.json"
        self.customers_path.write_text(
            json.dumps(["Ramesh Kumar", "Sharma Stationery", "Suresh"]),
            encoding="utf-8",
        )
        self.ledger = Ledger(
            hisab_path=self.hisab_path,
            customers_path=self.customers_path,
            today_fn=lambda: "2026-12-17",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_propose_does_not_write_and_confirm_writes(self) -> None:
        res = self.ledger.propose_entries(
            [
                {
                    "bucket": "udhaar",
                    "mode": "ADD",
                    "key": "Ramesh Kumar",
                    "value": 240,
                    "raw_text": "Ramesh Kumar ke 240 udhaar",
                },
                {
                    "bucket": "sales",
                    "mode": "ADD",
                    "key": "UPI",
                    "value": 500,
                    "raw_text": "UPI 500",
                },
            ]
        )
        self.assertEqual(res["status"], "pending")
        self.assertIn("Ramesh Kumar, 240 rupaye udhaar, sahi?", res["message"])
        self.assertFalse(self.hisab_path.exists())

        confirmed = self.ledger.confirm_entries()
        self.assertEqual(confirmed["balances"]["udhaar"]["Ramesh Kumar"], 240)
        self.assertEqual(confirmed["balances"]["sales"]["UPI"], 500)
        self.assertTrue(self.hisab_path.exists())

        # Confirming again without new pending entries must fail.
        with self.assertRaises(ValueError):
            self.ledger.confirm_entries()

    def test_confirm_without_propose_fails(self) -> None:
        with self.assertRaises(ValueError):
            self.ledger.confirm_entries()

    def test_cancel_pending_clears_entries(self) -> None:
        self.ledger.propose_entries(
            [
                {
                    "bucket": "stock",
                    "mode": "ADD",
                    "key": "A4 paper reams",
                    "value": 10,
                    "raw_text": "10 A4 reams aaye",
                }
            ]
        )
        msg = self.ledger.cancel_pending()
        self.assertIn("cancel", msg.lower())
        self.assertEqual(self.ledger.pending_entries, [])
        with self.assertRaises(ValueError):
            self.ledger.confirm_entries()

    def test_subtract_never_takes_stock_below_zero(self) -> None:
        self.ledger.propose_entries(
            [
                {
                    "bucket": "stock",
                    "mode": "ADD",
                    "key": "A4 paper reams",
                    "value": 3,
                    "raw_text": "3 reams",
                }
            ]
        )
        self.ledger.confirm_entries()

        self.ledger.propose_entries(
            [
                {
                    "bucket": "stock",
                    "mode": "SUBTRACT",
                    "key": "A4 paper reams",
                    "value": 5,
                    "raw_text": "5 reams gaye",
                }
            ]
        )
        with self.assertRaises(ValueError):
            self.ledger.confirm_entries()

        # Existing stock must remain untouched at 3.
        self.assertEqual(self.ledger.get_today_data()["stock"]["A4 paper reams"], 3)

    def test_overwrite_and_pending_jobs(self) -> None:
        self.ledger.propose_entries(
            [
                {
                    "bucket": "counters",
                    "mode": "ADD",
                    "key": "B&W prints",
                    "value": 400,
                    "raw_text": "400 B&W prints",
                },
                {
                    "bucket": "pending_jobs",
                    "mode": "ADD",
                    "key": "50 spiral binding",
                    "value": "50 spiral binding",
                    "raw_text": "kal 50 spiral binding",
                },
            ]
        )
        self.ledger.confirm_entries()

        self.ledger.propose_entries(
            [
                {
                    "bucket": "counters",
                    "mode": "OVERWRITE",
                    "key": "B&W prints",
                    "value": 650,
                    "raw_text": "total 650 B&W prints",
                }
            ]
        )
        confirmed = self.ledger.confirm_entries()
        self.assertEqual(confirmed["balances"]["counters"]["B&W prints"], 650)
        self.assertEqual(confirmed["balances"]["pending_jobs"], ["50 spiral binding"])

    def test_fuzzy_and_new_customer_matching(self) -> None:
        fuzzy = self.ledger.propose_entries(
            [
                {
                    "bucket": "udhaar",
                    "mode": "ADD",
                    "key": "Sharma",
                    "value": 150,
                    "raw_text": "Sharma 150 udhaar",
                }
            ]
        )
        self.assertEqual(fuzzy["status"], "needs_clarification")
        self.assertEqual(fuzzy["matched_name"], "Sharma Stationery")
        self.assertIn("Sharma Stationery, wahi jo pehle aaye the?", fuzzy["message"])
        self.assertEqual(self.ledger.pending_entries, [])

        new_cust = self.ledger.propose_entries(
            [
                {
                    "bucket": "jama",
                    "mode": "ADD",
                    "key": "Vikram",
                    "value": 300,
                    "raw_text": "Vikram 300 jama",
                }
            ]
        )
        self.assertEqual(new_cust["status"], "pending")
        self.assertIn("Vikram (naya customer), 300 rupaye jama, sahi?", new_cust["message"])

    def test_daily_summary_maths_thresholds_and_reminders(self) -> None:
        # Prior day balance for Ramesh (500) and Priya (800).
        self.hisab_path.write_text(
            json.dumps(
                {
                    "2026-12-16": {
                        "stock": {},
                        "counters": {},
                        "sales": {},
                        "udhaar": {"Ramesh Kumar": 500, "Priya": 800},
                        "jama": {},
                        "pending_jobs": [],
                    }
                }
            ),
            encoding="utf-8",
        )

        self.ledger.propose_entries(
            [
                {"bucket": "sales", "mode": "ADD", "key": "Cash", "value": 1200, "raw_text": "cash 1200"},
                {"bucket": "sales", "mode": "ADD", "key": "UPI", "value": 850, "raw_text": "upi 850"},
                {"bucket": "counters", "mode": "ADD", "key": "B&W prints", "value": 420, "raw_text": "420 bw"},
                {"bucket": "counters", "mode": "ADD", "key": "color prints", "value": 80, "raw_text": "80 color"},
                {"bucket": "udhaar", "mode": "ADD", "key": "Suresh", "value": 350, "raw_text": "suresh 350"},
                {"bucket": "udhaar", "mode": "ADD", "key": "Amit", "value": 100, "raw_text": "amit 100"},
                {"bucket": "jama", "mode": "ADD", "key": "Ramesh Kumar", "value": 200, "raw_text": "ramesh 200 jama"},
                {"bucket": "stock", "mode": "OVERWRITE", "key": "A4 paper reams", "value": 5, "raw_text": "5 reams"},
                {"bucket": "stock", "mode": "OVERWRITE", "key": "toner", "value": 3, "raw_text": "3 toner"},
                {"bucket": "stock", "mode": "OVERWRITE", "key": "binding covers", "value": 8, "raw_text": "8 covers"},
                {"bucket": "pending_jobs", "mode": "ADD", "key": "Sharma 100 prints", "value": "Sharma 100 prints", "raw_text": "sharma 100 prints"},
            ]
        )
        self.ledger.confirm_entries()

        summary = self.ledger.compute_daily_summary()
        self.assertEqual(summary["total_sales"], 2050)
        self.assertEqual(summary["total_prints"], 500)
        self.assertEqual(summary["udhaar_today"], 450)
        self.assertEqual(summary["jama_today"], 200)
        # Pending balances: Priya=800, Suresh=350, Ramesh=500-200=300, Amit=100 -> top 3 excludes Amit.
        self.assertEqual(
            summary["top_pending"],
            [("Priya", 800), ("Suresh", 350), ("Ramesh Kumar", 300)],
        )
        # Thresholds: A4 paper reams <= 5 (5), binding covers <= 10 (8), toner (3 > 2) excluded.
        low_items = {item["item"]: item["count"] for item in summary["low_stock"]}
        self.assertEqual(low_items, {"A4 paper reams": 5, "binding covers": 8})
        self.assertEqual(summary["pending_jobs"], ["Sharma 100 prints"])

        # Top 2 friendly Hinglish reminders under 25 words each.
        self.assertEqual(len(summary["reminders"]), 2)
        for reminder in summary["reminders"]:
            self.assertLess(len(reminder.split()), 25)

        telegram_msg = self.ledger.format_telegram_summary(summary)
        self.assertIn("Sales: Rs 2050 | Prints: 500", telegram_msg)
        self.assertIn("Priya", telegram_msg)
        self.assertIn("Suresh", telegram_msg)

        # Marking summarized must allow further entries/corrections afterwards.
        self.ledger.mark_summarized()
        self.assertTrue(self.ledger.get_today_data().get("summarized"))

        self.ledger.propose_entries(
            [{"bucket": "sales", "mode": "ADD", "key": "Cash", "value": 100, "raw_text": "100 aur cash"}]
        )
        after = self.ledger.confirm_entries()
        self.assertEqual(after["balances"]["sales"]["Cash"], 1300)
        self.assertTrue(after["balances"].get("summarized"))

        spoken_fail = self.ledger.format_spoken_summary(summary, telegram_ok=False)
        self.assertIn("2050", spoken_fail)
        self.assertIn("dikkat", spoken_fail.lower())

    def test_customer_balance_across_days(self) -> None:
        self.hisab_path.write_text(
            json.dumps(
                {
                    "2026-12-18": {
                        "stock": {},
                        "counters": {},
                        "sales": {},
                        "udhaar": {"Ramesh Kumar": 100},
                        "jama": {"Suresh": 20},
                        "pending_jobs": [],
                    }
                }
            ),
            encoding="utf-8",
        )
        tomorrow = Ledger(
            hisab_path=self.hisab_path,
            customers_path=self.customers_path,
            today_fn=lambda: "2026-12-19",
        )
        self.assertIn("100 rupaye udhaar baki", tomorrow.get_customer_balance("Ramesh Kumar"))
        self.assertIn("20 rupaye jama advance", tomorrow.get_customer_balance("Suresh"))
        self.assertIn("wahi jo pehle aaye the", tomorrow.get_customer_balance("Ramesh"))
        self.assertIn("Ramesh Kumar=100", tomorrow.format_open_balances_snapshot())


if __name__ == "__main__":
    unittest.main()
