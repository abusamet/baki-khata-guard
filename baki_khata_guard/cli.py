# SPDX-License-Identifier: MIT
# Author: Abu Samet Ibna Haque
"""Command line interface for baki-khata-guard."""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from datetime import date
from pathlib import Path

from .core import BUCKETS, audit_from_csv, mask_phone, reminder_drafts

BUCKET_LABELS = {
    "not_due": "not yet due",
    "1_30": "1-30 days overdue",
    "31_60": "31-60 days overdue",
    "61_90": "61-90 days overdue",
    "over_90": "over 90 days overdue",
}


def _render_text(result, shop_name: str) -> str:
    s = result.summary
    lines = [
        f"Baki khata audit as of {s['as_of']}",
        f"Customers: {s['customers']}  Owing: {s['customers_owing']}  "
        f"Outstanding: tk {s['total_outstanding']:,.2f}  Advance held: tk {s['total_advance_held']:,.2f}",
        "Aging:",
    ]
    for bucket in BUCKETS:
        lines.append(f"  {BUCKET_LABELS[bucket]:<22} tk {s['buckets'][bucket]:,.2f}")
    lines += [
        f"Expected collectable (estimate): tk {s['expected_collectable_estimate']:,.2f}  "
        f"Provision (estimate): tk {s['provision_estimate']:,.2f}",
        f"Concentration: top customer {s['top_customer_share_pct']}% of outstanding, "
        f"top 5 {s['top5_share_pct']}%",
        "",
        "Customers (collection priority order):",
    ]
    for r in result.customers:
        util = f" {r.utilization_pct}% of limit" if r.utilization_pct is not None else ""
        lines.append(
            f"  [{r.verdict}] {r.customer.customer_id} {r.customer.name} "
            f"{mask_phone(r.customer.phone)} owes tk {r.outstanding:,.2f}{util}"
            + (f", oldest {r.oldest_overdue_days}d overdue" if r.oldest_overdue_days else "")
        )
        for flag in r.flags:
            lines.append(f"      - {flag}")
    if result.issues:
        lines += ["", "Ledger issues to fix:"]
        lines += [f"  - {issue}" for issue in result.issues]
    if result.queue:
        lines += ["", "Reminder drafts (review before sending):"]
        for r in result.queue[:5]:
            drafts = reminder_drafts(r, shop_name)
            lines.append(f"  {r.customer.name}: {drafts['en']}")
            lines.append(f"  {r.customer.name} (BN): {drafts['bn']}")
    return "\n".join(lines)


def _render_json(result, shop_name: str) -> str:
    payload = {
        "summary": result.summary,
        "issues": result.issues,
        "customers": [
            {
                "customer_id": r.customer.customer_id,
                "name": r.customer.name,
                "phone_masked": mask_phone(r.customer.phone),
                "verdict": r.verdict,
                "outstanding": r.outstanding,
                "advance": r.advance,
                "credit_limit": r.customer.credit_limit,
                "utilization_pct": r.utilization_pct,
                "over_limit_by": r.over_limit_by,
                "buckets": r.buckets,
                "oldest_overdue_days": r.oldest_overdue_days,
                "last_activity": r.last_activity.isoformat() if r.last_activity else None,
                "last_payment": r.last_payment.isoformat() if r.last_payment else None,
                "flags": r.flags,
                "open_credits": [
                    {
                        "entry_id": oc.entry_id,
                        "memo_no": oc.memo_no,
                        "date": oc.entry_date.isoformat(),
                        "due_date": oc.due_date.isoformat(),
                        "original": oc.original,
                        "remaining": oc.remaining,
                    }
                    for oc in r.open_credits
                ],
                "reminder_drafts": reminder_drafts(r, shop_name) if r.outstanding > 0 else None,
            }
            for r in result.customers
        ],
        "collection_queue": [r.customer.customer_id for r in result.queue],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _render_csv(result) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["customer_id", "name", "phone_masked", "verdict", "outstanding",
                     "advance", "credit_limit", "utilization_pct", "over_limit_by",
                     "not_due", "1_30", "31_60", "61_90", "over_90",
                     "oldest_overdue_days", "last_activity", "last_payment"])
    for r in result.customers:
        writer.writerow([
            r.customer.customer_id, r.customer.name, mask_phone(r.customer.phone),
            r.verdict, f"{r.outstanding:.2f}", f"{r.advance:.2f}",
            f"{r.customer.credit_limit:.2f}",
            "" if r.utilization_pct is None else r.utilization_pct,
            f"{r.over_limit_by:.2f}",
            *[f"{r.buckets[b]:.2f}" for b in BUCKETS],
            r.oldest_overdue_days,
            r.last_activity.isoformat() if r.last_activity else "",
            r.last_payment.isoformat() if r.last_payment else "",
        ])
    return buffer.getvalue().rstrip("\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="baki-khata-guard",
        description="Offline audit of a Bangladeshi shop baki (credit) khata.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    audit_cmd = sub.add_parser("audit", help="audit customers + entries CSV files")
    audit_cmd.add_argument("--customers", required=True, help="customers CSV path")
    audit_cmd.add_argument("--entries", required=True, help="ledger entries CSV path")
    audit_cmd.add_argument("--as-of", default=date.today().isoformat(),
                           help="audit date YYYY-MM-DD (default: today)")
    audit_cmd.add_argument("--format", choices=("text", "json", "csv"), default="text")
    audit_cmd.add_argument("--dormant-days", type=int, default=60,
                           help="days without activity before a debtor counts as dormant")
    audit_cmd.add_argument("--shop-name", default="our shop",
                           help="shop name used in reminder drafts")
    audit_cmd.add_argument("--strict", action="store_true",
                           help="exit 1 when a serious overdue / over-limit customer exists")
    args = parser.parse_args(argv)

    try:
        customers_csv = Path(args.customers).read_text(encoding="utf-8-sig")
        entries_csv = Path(args.entries).read_text(encoding="utf-8-sig")
        as_of = date.fromisoformat(args.as_of)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    result = audit_from_csv(customers_csv, entries_csv, as_of, dormant_days=args.dormant_days)
    if args.format == "json":
        print(_render_json(result, args.shop_name))
    elif args.format == "csv":
        print(_render_csv(result))
    else:
        print(_render_text(result, args.shop_name))
    if args.strict and result.has_serious:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
