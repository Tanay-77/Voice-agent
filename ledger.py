from __future__ import annotations

import copy
from datetime import date
from difflib import SequenceMatcher
import json
import math
from pathlib import Path
from typing import Any, Callable

NUMERIC_BUCKETS = ("stock", "counters", "sales", "udhaar", "jama")
ALL_BUCKETS = (*NUMERIC_BUCKETS, "pending_jobs")
CUSTOMER_BUCKETS = ("udhaar", "jama")
VALID_MODES = ("ADD", "SUBTRACT", "OVERWRITE")
BASE_DIR = Path(__file__).resolve().parent

# Edit stock reorder thresholds here (case-insensitive item name -> count).
STOCK_THRESHOLDS: dict[str, int | float] = {
    "A4 paper reams": 5,
    "toner": 2,
    "binding covers": 10,
}


def _fmt_num(value: float | int) -> str:
    num = float(value)
    return str(int(num)) if num.is_integer() else f"{num:.2f}".rstrip("0").rstrip(".")


def _normalize_text(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _parse_amount(value: Any, *, mode: str) -> int | float:
    if isinstance(value, bool):
        raise ValueError("Amount must be a number, not boolean.")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Amount must be a valid number, got {value!r}.") from exc
    if not math.isfinite(num):
        raise ValueError("Amount must be finite.")
    if mode == "OVERWRITE":
        if num < 0:
            raise ValueError("Amount for OVERWRITE cannot be negative.")
    elif num <= 0:
        raise ValueError(f"Amount for {mode} must be greater than 0.")
    return int(num) if num.is_integer() else round(num, 2)


def _extract_job_text(key: str, value: Any) -> str:
    k = key.strip()
    if isinstance(value, str):
        v = value.strip()
        if v and k.lower() in ("", "job", "task", "pending_job", "pending_jobs"):
            return v
    return k


def _match_customer(name: str, customers: list[str]) -> tuple[str, str | None]:
    """Return ('exact', canonical), ('fuzzy', candidate), or ('new', None)."""
    query = _normalize_text(name)
    if not query:
        raise ValueError("Customer name cannot be empty.")

    for customer in customers:
        if _normalize_text(customer) == query:
            return ("exact", customer)

    best_name: str | None = None
    best_score = 0.0
    query_tokens = [t for t in query.split() if len(t) >= 3]

    for customer in customers:
        cand = _normalize_text(customer)
        if not cand:
            continue
        score = SequenceMatcher(None, query, cand).ratio()
        cand_tokens = [t for t in cand.split() if len(t) >= 3]
        for qt in query_tokens:
            for ct in cand_tokens:
                if qt == ct or (len(qt) >= 4 and (qt in ct or ct in qt)):
                    score = max(score, 0.85)
                else:
                    score = max(score, SequenceMatcher(None, qt, ct).ratio())
        if score > best_score:
            best_score = score
            best_name = customer

    if best_name is not None and best_score >= 0.62:
        return ("fuzzy", best_name)
    return ("new", None)


def _format_readback(entry: dict[str, Any], *, is_new_customer: bool) -> str:
    bucket = entry["bucket"]
    mode = entry["mode"]
    key = entry["key"]
    suffix = " (naya customer)" if is_new_customer else ""

    if bucket == "pending_jobs":
        job = _extract_job_text(key, entry["value"])
        if mode == "SUBTRACT":
            return f"Kal ke kaam se '{job}' hata dein, sahi?"
        if mode == "OVERWRITE":
            return f"Kal ke kaam mein sirf '{job}' rakhein, sahi?"
        return f"Kal ke liye kaam '{job}', sahi?"

    amt = _fmt_num(entry["value"])
    if bucket in CUSTOMER_BUCKETS:
        if mode == "SUBTRACT":
            return f"{key}{suffix}, {amt} rupaye {bucket} kam karein, sahi?"
        if mode == "OVERWRITE":
            return f"{key}{suffix}, {bucket} {amt} rupaye set karein, sahi?"
        return f"{key}{suffix}, {amt} rupaye {bucket}, sahi?"

    if bucket == "sales":
        if mode == "SUBTRACT":
            return f"{key} sale se {amt} rupaye kam karein, sahi?"
        if mode == "OVERWRITE":
            return f"{key} sale {amt} rupaye set karein, sahi?"
        return f"{key} sale {amt} rupaye, sahi?"

    if mode == "SUBTRACT":
        return f"{key}, {amt} {bucket} se kam karein, sahi?"
    if mode == "OVERWRITE":
        return f"{key}, {bucket} {amt} set karein, sahi?"
    return f"{key}, {amt} {bucket} mein add karein, sahi?"


class Ledger:
    """Manages daily shop ledger persistence in hisab.json with pending confirmation."""

    def __init__(
        self,
        hisab_path: str | Path = BASE_DIR / "hisab.json",
        customers_path: str | Path = BASE_DIR / "customers.json",
        today_fn: Callable[[], str] | None = None,
        stock_thresholds: dict[str, int | float] | None = None,
    ) -> None:
        self.hisab_path = Path(hisab_path)
        self.customers_path = Path(customers_path)
        self._today_fn = today_fn or (lambda: date.today().isoformat())
        self.stock_thresholds = (
            dict(STOCK_THRESHOLDS) if stock_thresholds is None else dict(stock_thresholds)
        )
        self._pending: list[dict[str, Any]] = []

    @property
    def today_iso(self) -> str:
        return self._today_fn()

    @property
    def pending_entries(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._pending)

    def load_customers(self) -> list[str]:
        if not self.customers_path.exists():
            return []
        raw = json.loads(self.customers_path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("customers.json must contain a JSON list of names.")
        return [str(name).strip() for name in raw if str(name).strip()]

    def _load_hisab(self) -> dict[str, dict[str, Any]]:
        if not self.hisab_path.exists():
            return {}
        raw = json.loads(self.hisab_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("hisab.json must contain a JSON object keyed by ISO date.")
        return raw

    def _empty_day(self) -> dict[str, Any]:
        return {
            "stock": {},
            "counters": {},
            "sales": {},
            "udhaar": {},
            "jama": {},
            "pending_jobs": [],
        }

    def get_today_data(self) -> dict[str, Any]:
        hisab = self._load_hisab()
        day = copy.deepcopy(hisab.get(self.today_iso, {}))
        base = self._empty_day()
        for bucket in NUMERIC_BUCKETS:
            if isinstance(day.get(bucket), dict):
                base[bucket] = day[bucket]
        if isinstance(day.get("pending_jobs"), list):
            base["pending_jobs"] = [str(item) for item in day["pending_jobs"]]
        if day.get("summarized"):
            base["summarized"] = True
        return base

    def format_today_snapshot(self) -> str:
        day = self.get_today_data()
        parts: list[str] = []
        for bucket in NUMERIC_BUCKETS:
            items = day[bucket]
            if items:
                joined = ", ".join(f"{k}={_fmt_num(v)}" for k, v in items.items())
                parts.append(f"{bucket}: {joined}")
        if day["pending_jobs"]:
            parts.append(f"pending_jobs: {', '.join(day['pending_jobs'])}")
        return " | ".join(parts) if parts else "Aaj abhi tak koi entry nahi hui hai."

    def propose_entries(self, entries: list[dict[str, Any]]) -> dict[str, Any]:
        """Validate entries, run customer name matching, and store pending without writing."""
        if not entries:
            raise ValueError("At least one entry is required.")

        customers = self.load_customers()
        staged: list[dict[str, Any]] = []
        readbacks: list[str] = []

        for raw in entries:
            bucket = str(raw.get("bucket", "")).strip()
            mode = str(raw.get("mode", "")).strip().upper()
            key = str(raw.get("key", "")).strip()
            raw_text = str(raw.get("raw_text", "")).strip()
            confirm_new = bool(raw.get("confirm_new_customer", False))

            if bucket not in ALL_BUCKETS:
                raise ValueError(f"Invalid bucket '{bucket}'.")
            if mode not in VALID_MODES:
                raise ValueError(f"Invalid mode '{mode}'.")
            if not key and bucket != "pending_jobs":
                raise ValueError("Entry key cannot be empty.")

            if bucket == "pending_jobs":
                job = _extract_job_text(key, raw.get("value", ""))
                if not job:
                    raise ValueError("Pending job text cannot be empty.")
                parsed_value: Any = job
            else:
                parsed_value = _parse_amount(raw.get("value"), mode=mode)

            is_new_customer = False
            if bucket in CUSTOMER_BUCKETS and not confirm_new:
                match_kind, matched = _match_customer(key, customers)
                if match_kind == "fuzzy" and matched is not None:
                    self._pending = []
                    return {
                        "status": "needs_clarification",
                        "matched_name": matched,
                        "message": f"{matched}, wahi jo pehle aaye the?",
                        "pending_count": 0,
                    }
                if match_kind == "exact" and matched is not None:
                    key = matched
                else:
                    is_new_customer = True
            elif bucket in CUSTOMER_BUCKETS and confirm_new:
                is_new_customer = True

            normalized = {
                "bucket": bucket,
                "mode": mode,
                "key": key,
                "value": parsed_value,
                "raw_text": raw_text,
            }
            staged.append(normalized)
            readbacks.append(_format_readback(normalized, is_new_customer=is_new_customer))

        self._pending = staged
        return {
            "status": "pending",
            "message": " ".join(readbacks),
            "pending_count": len(staged),
        }

    def confirm_entries(self) -> dict[str, Any]:
        """Apply pending entries to hisab.json; fails if nothing is pending or stock < 0."""
        if not self._pending:
            raise ValueError("No pending entries to confirm. Call propose_entries first.")

        hisab = self._load_hisab()
        day = self.get_today_data()

        for entry in self._pending:
            bucket = entry["bucket"]
            mode = entry["mode"]
            key = entry["key"]
            value = entry["value"]

            if bucket == "pending_jobs":
                job = str(value).strip()
                jobs: list[str] = day["pending_jobs"]
                if mode == "ADD":
                    if all(_normalize_text(j) != _normalize_text(job) for j in jobs):
                        jobs.append(job)
                elif mode == "SUBTRACT":
                    day["pending_jobs"] = [
                        j for j in jobs if _normalize_text(j) != _normalize_text(job)
                    ]
                elif mode == "OVERWRITE":
                    day["pending_jobs"] = [job] if job else []
                continue

            bucket_map: dict[str, int | float] = day[bucket]
            current = float(bucket_map.get(key, 0))
            amount = float(value)

            if mode == "ADD":
                updated = current + amount
            elif mode == "SUBTRACT":
                updated = current - amount
                if bucket == "stock" and updated < 0:
                    raise ValueError(
                        f"Cannot subtract {_fmt_num(amount)} from stock '{key}': "
                        f"only {_fmt_num(current)} available."
                    )
            else:  # OVERWRITE
                updated = amount

            bucket_map[key] = int(updated) if updated.is_integer() else round(updated, 2)

        hisab[self.today_iso] = day
        self._write_hisab(hisab)
        self._pending = []

        return {
            "date": self.today_iso,
            "balances": day,
            "snapshot": self.format_today_snapshot(),
        }

    def _write_hisab(self, hisab: dict[str, dict[str, Any]]) -> None:
        self.hisab_path.parent.mkdir(parents=True, exist_ok=True)
        self.hisab_path.write_text(
            json.dumps(hisab, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def cancel_pending(self) -> str:
        """Clear any unconfirmed pending entries in memory."""
        had_pending = bool(self._pending)
        self._pending = []
        if had_pending:
            return "Pending entries cancel kar di hain."
        return "Abhi koi pending entry nahi hai."

    def _all_customer_balances(
        self, hisab: dict[str, dict[str, Any]]
    ) -> tuple[dict[str, float], dict[str, str]]:
        """Aggregate (udhaar - jama) per normalized customer name up to today_iso."""
        today = self.today_iso
        balances_by_key: dict[str, float] = {}
        display_names: dict[str, str] = {}
        for day_key, record in hisab.items():
            if day_key > today or not isinstance(record, dict):
                continue
            for cust, amt in (record.get("udhaar") or {}).items():
                norm = _normalize_text(str(cust))
                display_names.setdefault(norm, str(cust).strip())
                balances_by_key[norm] = balances_by_key.get(norm, 0.0) + float(amt)
            for cust, amt in (record.get("jama") or {}).items():
                norm = _normalize_text(str(cust))
                display_names.setdefault(norm, str(cust).strip())
                balances_by_key[norm] = balances_by_key.get(norm, 0.0) - float(amt)
        return balances_by_key, display_names

    def format_open_balances_snapshot(self) -> str:
        """Return a short snapshot of customers who currently owe udhaar across all dates."""
        balances_by_key, display_names = self._all_customer_balances(self._load_hisab())
        open_items = [
            (display_names[norm], bal)
            for norm, bal in balances_by_key.items()
            if bal > 0
        ]
        open_items.sort(key=lambda item: (-item[1], item[0].lower()))
        if not open_items:
            return "Koi pending udhaar nahi hai."
        return ", ".join(f"{name}={_fmt_num(bal)}" for name, bal in open_items[:10])

    def get_customer_balance(self, customer_name: str = "") -> str:
        """Look up a customer's total pending udhaar across all dates up to today."""
        balances_by_key, display_names = self._all_customer_balances(self._load_hisab())
        query = customer_name.strip()
        if not query:
            return f"Open udhaar: {self.format_open_balances_snapshot()}"

        # Match against both customers.json and any names already in hisab.json.
        known: list[str] = list(self.load_customers())
        seen = {_normalize_text(name) for name in known}
        for norm, disp in display_names.items():
            if norm not in seen:
                known.append(disp)
                seen.add(norm)

        match_kind, matched = _match_customer(query, known)
        if match_kind == "fuzzy" and matched is not None:
            return f"{matched}, wahi jo pehle aaye the?"
        if match_kind == "new" or matched is None:
            return f"{query} ka koi hisab nahi mila."

        norm = _normalize_text(matched)
        bal = balances_by_key.get(norm, 0.0)
        if bal > 0:
            return f"{matched} par total {_fmt_num(bal)} rupaye udhaar baki hai."
        if bal < 0:
            return f"{matched} ka {_fmt_num(abs(bal))} rupaye jama advance hai."
        return f"{matched} ka koi udhaar baki nahi hai."

    def compute_daily_summary(self) -> dict[str, Any]:
        """Compute today's totals, top pending balances, low stock items, and reminders."""
        hisab = self._load_hisab()
        today = self.today_iso
        day = self.get_today_data()

        sales_map: dict[str, int | float] = day["sales"]
        total_sales = sum(float(v) for v in sales_map.values())
        total_prints = sum(float(v) for v in day["counters"].values())
        udhaar_today = sum(float(v) for v in day["udhaar"].values())
        jama_today = sum(float(v) for v in day["jama"].values())

        balances_by_key, display_names = self._all_customer_balances(hisab)

        pending_list = [
            (
                display_names[norm],
                int(bal) if bal.is_integer() else round(bal, 2),
            )
            for norm, bal in balances_by_key.items()
            if bal > 0
        ]
        pending_list.sort(key=lambda item: (-float(item[1]), item[0].lower()))
        top_pending = pending_list[:3]

        threshold_lookup = {_normalize_text(k): v for k, v in self.stock_thresholds.items()}
        low_stock: list[dict[str, Any]] = []
        for item, count in day["stock"].items():
            norm_item = _normalize_text(item)
            if norm_item in threshold_lookup and float(count) <= float(threshold_lookup[norm_item]):
                low_stock.append(
                    {
                        "item": item,
                        "count": int(count) if float(count).is_integer() else round(float(count), 2),
                        "threshold": threshold_lookup[norm_item],
                    }
                )

        reminders = [
            (
                f"Namaste {name} ji, aapke {_fmt_num(bal)} rupaye udhaar baki hain. "
                "Jab suvidha ho tab bhej dijiyega, dhanyavaad!"
            )
            for name, bal in top_pending[:2]
        ]

        return {
            "date": today,
            "total_sales": int(total_sales) if total_sales.is_integer() else round(total_sales, 2),
            "sales_breakdown": sales_map,
            "total_prints": int(total_prints) if total_prints.is_integer() else round(total_prints, 2),
            "udhaar_today": int(udhaar_today) if udhaar_today.is_integer() else round(udhaar_today, 2),
            "jama_today": int(jama_today) if jama_today.is_integer() else round(jama_today, 2),
            "top_pending": top_pending,
            "low_stock": low_stock,
            "pending_jobs": list(day["pending_jobs"]),
            "reminders": reminders,
        }

    def mark_summarized(self) -> None:
        """Mark today's record as summarized in hisab.json without blocking further edits."""
        hisab = self._load_hisab()
        day = self.get_today_data()
        day["summarized"] = True
        hisab[self.today_iso] = day
        self._write_hisab(hisab)

    def format_telegram_summary(self, summary: dict[str, Any]) -> str:
        """Format a short, clean Telegram report with copy-ready Hinglish reminders."""
        lines = [
            f"Hisab Summary ({summary['date']})",
            f"Sales: Rs {_fmt_num(summary['total_sales'])} | Prints: {_fmt_num(summary['total_prints'])}",
            f"Udhaar today: Rs {_fmt_num(summary['udhaar_today'])} | Jama today: Rs {_fmt_num(summary['jama_today'])}",
        ]
        if summary["top_pending"]:
            pending_txt = ", ".join(
                f"{name} Rs {_fmt_num(bal)}" for name, bal in summary["top_pending"]
            )
            lines.append(f"Top baki: {pending_txt}")
        if summary["low_stock"]:
            low_txt = ", ".join(
                f"{s['item']} ({_fmt_num(s['count'])})" for s in summary["low_stock"]
            )
            lines.append(f"Low stock: {low_txt}")
        if summary["pending_jobs"]:
            lines.append(f"Kal ke kaam: {', '.join(summary['pending_jobs'])}")
        if summary["reminders"]:
            lines.append("Reminders:")
            for msg in summary["reminders"]:
                lines.append(f"- {msg}")
        return "\n".join(lines)

    def format_spoken_summary(self, summary: dict[str, Any], *, telegram_ok: bool) -> str:
        """Build a 2-sentence Hinglish spoken summary."""
        extras: list[str] = []
        if summary["low_stock"]:
            extras.append(f"{len(summary['low_stock'])} item kam stock mein hain")
        if summary["pending_jobs"]:
            extras.append(f"kal ke {len(summary['pending_jobs'])} kaam baki hain")
        extra_clause = f", aur {' aur '.join(extras)}" if extras else ""

        sentence_1 = (
            f"Aaj ki total sale {_fmt_num(summary['total_sales'])} rupaye, "
            f"prints {_fmt_num(summary['total_prints'])}, "
            f"naya udhaar {_fmt_num(summary['udhaar_today'])} aur jama {_fmt_num(summary['jama_today'])} rupaye hai"
            f"{extra_clause}."
        )
        sentence_2 = (
            "Telegram par poori summary aur reminders bhej diye hain."
            if telegram_ok
            else "Lekin Telegram par summary bhejne mein dikkat aayi."
        )
        return f"{sentence_1} {sentence_2}"
