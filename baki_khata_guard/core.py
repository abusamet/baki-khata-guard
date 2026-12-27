# SPDX-License-Identifier: MIT
# Author: Abu Samet Ibna Haque
"""Offline audit engine for a Bangladeshi shop baki (credit) khata.

The shop exports two CSV files it already keeps -- customers and ledger
entries -- and this module answers, deterministically and offline:

* who owes how much, after payments are applied oldest-due-first (FIFO);
* how old the outstanding money is (five aging buckets);
* who is over their credit limit, dormant, or broke a payment promise;
* which entries look wrong (duplicate memo, unknown customer, future
  date, duplicate customer phone, overpayment held as advance);
* a prioritised collection queue with polite English/Bangla drafts.

No network, no account, no interest calculation. Recovery-rate haircuts
are explicit, configurable estimates -- never presented as facts.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Sequence

BUCKETS = ("not_due", "1_30", "31_60", "61_90", "over_90")
DEFAULT_RECOVERY = {
    "not_due": 1.00,
    "1_30": 0.90,
    "31_60": 0.75,
    "61_90": 0.50,
    "over_90": 0.25,
}
ENTRY_TYPES = ("credit", "payment", "return", "writeoff")
SETTLING_TYPES = ("payment", "return", "writeoff")


def _parse_date(value: str) -> Optional[date]:
    value = (value or "").strip()
    if not value:
        return None
    return date.fromisoformat(value)


def _money(value: str) -> float:
    text = (value or "").strip().replace(",", "").replace("৳", "")
    if text in ("", "-"):
        return 0.0
    return float(text)


def normalize_phone(raw: str) -> str:
    """Normalise a Bangladeshi mobile number to 01XXXXXXXXX form."""
    digits = re.sub(r"\D", "", raw or "")
    # Bangla digits typed in a sheet
    bangla = "০১২৩৪৫৬৭৮৯"
    digits = "".join(str(bangla.index(c)) if c in bangla else c for c in (raw or "") if c.isdigit() or c in bangla)
    if digits.startswith("880"):
        digits = digits[3:]
    if digits and not digits.startswith("0"):
        digits = "0" + digits
    return digits


def mask_phone(raw: str) -> str:
    phone = normalize_phone(raw)
    if len(phone) >= 7:
        return phone[:3] + "****" + phone[-3:]
    return "***" if phone else ""


@dataclass
class Customer:
    customer_id: str
    name: str
    phone: str = ""
    credit_limit: float = 0.0
    terms_days: int = 30
    last_promise_date: Optional[date] = None
    status: str = "active"


@dataclass
class Entry:
    entry_id: str
    customer_id: str
    entry_date: date
    entry_type: str
    amount: float
    memo_no: str = ""
    method: str = ""
    due_date: Optional[date] = None


@dataclass
class OpenCredit:
    entry_id: str
    memo_no: str
    entry_date: date
    due_date: date
    original: float
    remaining: float

    def bucket(self, as_of: date) -> str:
        overdue = (as_of - self.due_date).days
        if overdue <= 0:
            return "not_due"
        if overdue <= 30:
            return "1_30"
        if overdue <= 60:
            return "31_60"
        if overdue <= 90:
            return "61_90"
        return "over_90"

    def days_overdue(self, as_of: date) -> int:
        return max(0, (as_of - self.due_date).days)


@dataclass
class CustomerResult:
    customer: Customer
    total_credit: float = 0.0
    total_settled: float = 0.0
    outstanding: float = 0.0
    advance: float = 0.0
    buckets: Dict[str, float] = field(default_factory=lambda: {b: 0.0 for b in BUCKETS})
    open_credits: List[OpenCredit] = field(default_factory=list)
    last_activity: Optional[date] = None
    last_payment: Optional[date] = None
    verdict: str = "CLEAR"
    flags: List[str] = field(default_factory=list)
    score: float = 0.0
    oldest_overdue_days: int = 0

    @property
    def over_limit_by(self) -> float:
        if self.customer.credit_limit > 0:
            return max(0.0, self.outstanding - self.customer.credit_limit)
        return 0.0

    @property
    def utilization_pct(self) -> Optional[float]:
        if self.customer.credit_limit > 0:
            return round(100.0 * self.outstanding / self.customer.credit_limit, 1)
        return None

    @property
    def overdue_amount(self) -> float:
        return round(sum(v for k, v in self.buckets.items() if k != "not_due"), 2)



@dataclass
class AuditResult:
    as_of: date
    customers: List[CustomerResult]
    issues: List[str]
    summary: Dict[str, object]
    queue: List[CustomerResult]

    @property
    def has_serious(self) -> bool:
        return bool(self.summary.get("serious_count"))


def read_customers(text: str) -> List[Customer]:
    rows = list(csv.DictReader(io.StringIO(text)))
    customers = []
    for row in rows:
        cid = (row.get("customer_id") or "").strip()
        if not cid:
            continue
        terms = (row.get("terms_days") or "").strip()
        customers.append(Customer(
            customer_id=cid,
            name=(row.get("name") or cid).strip(),
            phone=(row.get("phone") or "").strip(),
            credit_limit=_money(row.get("credit_limit") or ""),
            terms_days=int(float(terms)) if terms else 30,
            last_promise_date=_parse_date(row.get("last_promise_date") or ""),
            status=((row.get("status") or "active").strip().lower() or "active"),
        ))
    return customers


def read_entries(text: str) -> List[Entry]:
    rows = list(csv.DictReader(io.StringIO(text)))
    entries = []
    for row in rows:
        eid = (row.get("entry_id") or "").strip()
        if not eid:
            continue
        entries.append(Entry(
            entry_id=eid,
            customer_id=(row.get("customer_id") or "").strip(),
            entry_date=_parse_date(row.get("date") or "") or date.min,
            entry_type=((row.get("type") or "").strip().lower()),
            amount=_money(row.get("amount") or ""),
            memo_no=(row.get("memo_no") or "").strip(),
            method=(row.get("method") or "").strip(),
            due_date=_parse_date(row.get("due_date") or ""),
        ))
    return entries


def audit(
    customers: Sequence[Customer],
    entries: Sequence[Entry],
    as_of: date,
    dormant_days: int = 60,
    recovery: Optional[Dict[str, float]] = None,
) -> AuditResult:
    rates = dict(DEFAULT_RECOVERY)
    if recovery:
        rates.update(recovery)
    issues: List[str] = []

    by_id: Dict[str, Customer] = {}
    for cust in customers:
        if cust.customer_id in by_id:
            issues.append(f"duplicate customer_id {cust.customer_id}")
            continue
        by_id[cust.customer_id] = cust

    # Same phone under two customer ids: the classic two-pages-one-person khata error.
    phone_owner: Dict[str, str] = {}
    for cust in by_id.values():
        phone = normalize_phone(cust.phone)
        if len(phone) >= 11:
            if phone in phone_owner and phone_owner[phone] != cust.customer_id:
                issues.append(
                    f"same phone {mask_phone(phone)} on customers "
                    f"{phone_owner[phone]} and {cust.customer_id} -- merge the pages"
                )
            else:
                phone_owner[phone] = cust.customer_id
        elif cust.phone:
            issues.append(f"customer {cust.customer_id} phone looks incomplete: {mask_phone(cust.phone)}")
        else:
            issues.append(f"customer {cust.customer_id} ({cust.name}) has no phone -- baki without a phone is hard to collect")

    results: Dict[str, CustomerResult] = {
        cid: CustomerResult(customer=c) for cid, c in by_id.items()
    }

    seen_entry_ids = set()
    memo_owner: Dict[str, str] = {}
    valid: List[Entry] = []
    for entry in entries:
        if entry.entry_id in seen_entry_ids:
            issues.append(f"duplicate entry_id {entry.entry_id} ignored")
            continue
        seen_entry_ids.add(entry.entry_id)
        if entry.customer_id not in by_id:
            issues.append(f"entry {entry.entry_id} names unknown customer {entry.customer_id} -- excluded")
            continue
        if entry.entry_type not in ENTRY_TYPES:
            issues.append(f"entry {entry.entry_id} has unknown type '{entry.entry_type}' -- excluded")
            continue
        if entry.amount <= 0:
            issues.append(f"entry {entry.entry_id} amount must be positive -- excluded")
            continue
        if entry.entry_date > as_of:
            issues.append(f"entry {entry.entry_id} is dated after {as_of.isoformat()} -- excluded")
            continue
        if entry.entry_type == "credit" and entry.memo_no:
            key = entry.memo_no.strip().lower()
            if key in memo_owner:
                issues.append(
                    f"memo {entry.memo_no} used by both {memo_owner[key]} and {entry.entry_id} -- check for a double entry"
                )
            else:
                memo_owner[key] = entry.entry_id
        valid.append(entry)

    # FIFO: settle oldest-due credit first so aging stays honest.
    by_customer: Dict[str, List[Entry]] = {cid: [] for cid in by_id}
    for entry in valid:
        by_customer[entry.customer_id].append(entry)

    for cid, cust_entries in by_customer.items():
        result = results[cid]
        cust = by_id[cid]
        credits = sorted(
            (e for e in cust_entries if e.entry_type == "credit"),
            key=lambda e: (e.due_date or e.entry_date + timedelta(days=cust.terms_days), e.entry_date, e.entry_id),
        )
        open_credits: List[OpenCredit] = []
        for e in credits:
            due = e.due_date or (e.entry_date + timedelta(days=cust.terms_days))
            open_credits.append(OpenCredit(e.entry_id, e.memo_no, e.entry_date, due, e.amount, e.amount))
            result.total_credit += e.amount

        settling = sorted(
            (e for e in cust_entries if e.entry_type in SETTLING_TYPES),
            key=lambda e: (e.entry_date, e.entry_id),
        )
        advance = 0.0
        for e in settling:
            result.total_settled += e.amount
            left = e.amount
            for oc in open_credits:
                if left <= 0:
                    break
                if oc.remaining <= 0:
                    continue
                take = min(oc.remaining, left)
                oc.remaining = round(oc.remaining - take, 2)
                left = round(left - take, 2)
            if left > 0:
                advance = round(advance + left, 2)

        result.open_credits = [oc for oc in open_credits if oc.remaining > 0]
        result.outstanding = round(sum(oc.remaining for oc in result.open_credits), 2)
        result.advance = advance
        for oc in result.open_credits:
            result.buckets[oc.bucket(as_of)] = round(result.buckets[oc.bucket(as_of)] + oc.remaining, 2)

        dates = [e.entry_date for e in cust_entries]
        result.last_activity = max(dates) if dates else None
        payments = [e.entry_date for e in cust_entries if e.entry_type == "payment"]
        result.last_payment = max(payments) if payments else None

        # Flags and verdict, most serious first.
        flags = result.flags
        oldest = max((oc.days_overdue(as_of) for oc in result.open_credits), default=0)
        dormant = (
            result.outstanding > 0
            and result.last_activity is not None
            and (as_of - result.last_activity).days >= dormant_days
        )
        promise_broken = (
            cust.last_promise_date is not None
            and cust.last_promise_date < as_of
            and result.outstanding > 0
            and (result.last_payment is None or result.last_payment < cust.last_promise_date)
        )
        if result.buckets["over_90"] > 0:
            flags.append(f"tk {result.buckets['over_90']:,.2f} is over 90 days overdue")
        if result.over_limit_by > 0:
            flags.append(f"over credit limit by tk {result.over_limit_by:,.2f} -- stop new baki until paid down")
        if dormant:
            flags.append(f"no activity for {(as_of - result.last_activity).days} days with money still due")
        if promise_broken:
            flags.append(f"promised to pay by {cust.last_promise_date.isoformat()} and has not")
        if advance > 0:
            flags.append(f"tk {advance:,.2f} paid beyond dues -- held as advance, confirm with customer")
        if cust.status != "active" and result.outstanding > 0:
            flags.append(f"customer marked {cust.status} but still owes tk {result.outstanding:,.2f}")

        if result.outstanding == 0 and advance > 0:
            result.verdict = "ADVANCE_HELD"
        elif result.outstanding == 0:
            result.verdict = "CLEAR"
        elif result.buckets["over_90"] > 0:
            result.verdict = "SERIOUS_OVERDUE"
        elif result.over_limit_by > 0:
            result.verdict = "OVER_LIMIT"
        elif dormant:
            result.verdict = "DORMANT_RISK"
        elif result.overdue_amount > 0:
            result.verdict = "OVERDUE"
        else:
            result.verdict = "WITHIN_TERMS"

        # Collection priority: older money weighs more.
        result.score = round(
            result.buckets["over_90"] * 4
            + result.buckets["61_90"] * 3
            + result.buckets["31_60"] * 2
            + result.buckets["1_30"] * 1
            + result.over_limit_by * 2
            + (500 if promise_broken else 0)
            + (500 if dormant else 0),
            2,
        )
        result.oldest_overdue_days = oldest

    ordered = sorted(results.values(), key=lambda r: (-r.score, -r.outstanding, r.customer.customer_id))
    queue = [r for r in ordered if r.outstanding > 0 and (r.overdue_amount > 0 or r.over_limit_by > 0)]

    total_outstanding = round(sum(r.outstanding for r in ordered), 2)
    bucket_totals = {b: round(sum(r.buckets[b] for r in ordered), 2) for b in BUCKETS}
    expected = round(sum(bucket_totals[b] * rates[b] for b in BUCKETS), 2)
    owing = [r for r in ordered if r.outstanding > 0]
    top_share = (
        round(100.0 * owing[0].outstanding / total_outstanding, 1)
        if owing and total_outstanding else 0.0
    )
    top5_share = (
        round(100.0 * sum(r.outstanding for r in owing[:5]) / total_outstanding, 1)
        if owing and total_outstanding else 0.0
    )
    serious = sum(1 for r in ordered if r.verdict in ("SERIOUS_OVERDUE", "OVER_LIMIT"))

    summary: Dict[str, object] = {
        "as_of": as_of.isoformat(),
        "customers": len(ordered),
        "customers_owing": len(owing),
        "total_credit": round(sum(r.total_credit for r in ordered), 2),
        "total_settled": round(sum(r.total_settled for r in ordered), 2),
        "total_outstanding": total_outstanding,
        "total_advance_held": round(sum(r.advance for r in ordered), 2),
        "buckets": bucket_totals,
        "expected_collectable_estimate": expected,
        "provision_estimate": round(total_outstanding - expected, 2),
        "recovery_rates_used": rates,
        "top_customer_share_pct": top_share,
        "top5_share_pct": top5_share,
        "over_limit_count": sum(1 for r in ordered if r.over_limit_by > 0),
        "serious_count": serious,
        "issue_count": len(issues),
    }
    return AuditResult(as_of=as_of, customers=ordered, issues=issues, summary=summary, queue=queue)


def reminder_drafts(result: CustomerResult, shop_name: str = "our shop") -> Dict[str, str]:
    """Polite reminder drafts. The shop owner reviews and sends them."""
    cust = result.customer
    amount = f"{result.outstanding:,.0f}"
    oldest = result.oldest_overdue_days
    en = (
        f"Assalamu alaikum {cust.name}, this is {shop_name}. "
        f"Your baki balance with us is tk {amount}"
        + (f", oldest due {oldest} days ago" if oldest else "")
        + ". Please pay when convenient, or tell us a date that works for you. Thank you."
    )
    bn = (
        f"আসসালামু আলাইকুম {cust.name}, {shop_name} থেকে বলছি। "
        f"আপনার বাকি আছে {amount} টাকা"
        + (f", সবচেয়ে পুরনো বাকি {oldest} দিন আগের" if oldest else "")
        + "। সুবিধামতো পরিশোধ করলে ভালো হয়, অথবা একটি তারিখ জানালে আমরা সেই অনুযায়ী অপেক্ষা করব। ধন্যবাদ।"
    )
    return {"en": en, "bn": bn}


def audit_from_csv(customers_csv: str, entries_csv: str, as_of: date, **kwargs) -> AuditResult:
    return audit(read_customers(customers_csv), read_entries(entries_csv), as_of, **kwargs)
