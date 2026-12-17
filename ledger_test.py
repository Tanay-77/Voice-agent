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


if __name__ == "__main__":
    unittest.main()
