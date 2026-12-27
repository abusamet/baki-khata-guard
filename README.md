<p align="center">
  <img src="assets/banner.svg" alt="baki-khata-guard" width="100%">
</p>

<h1 align="center">baki-khata-guard</h1>

<p align="center"><strong>Who owes what, since when, and who to call first — an offline audit of your shop's baki khata.</strong></p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="License: MIT">
  <img src="https://img.shields.io/github/actions/workflow/status/abusamet/baki-khata-guard/ci.yml?branch=main" alt="CI">
  <img src="https://img.shields.io/badge/version-0.1.0-blue" alt="Version 0.1.0">
  <img src="https://img.shields.io/badge/python-3.9%2B-blue" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/PRs-welcome-brightgreen" alt="PRs welcome">
</p>

## Why this exists

Almost every neighbourhood shop in Bangladesh sells on baki — trust-based
credit written in a khata. The book fails quietly: part payments crossed
out until nobody can read the page, two pages for the same "Rahim bhai",
an old due from last Eid that nobody chases until it is too old to ask
for, and no credit limit until the balance is already out of reach.

Digital khata apps exist, and they are good at recording. This tool does
the other job: it **audits** the ledger you already have. Export two CSV
files, run one command offline, and get FIFO-allocated balances, aging
buckets, limit breaches, dormant debtors, broken promises, ledger
mistakes, and a collection queue with polite Bangla/English reminder
drafts. No account, no network, no dependency beyond Python's standard
library.

## Key features

- **FIFO allocation** — payments, returns and write-offs settle the
  oldest-due credit first, so aging stays honest instead of flattering.
- **Five aging buckets** — not yet due, 1–30, 31–60, 61–90 and over 90
  days overdue, per customer and for the whole shop.
- **Credit-limit guard** — utilisation percentage and over-limit amount;
  the verdict tells you when to stop new baki.
- **Dormant and broken-promise flags** — no activity for 60+ days with
  money due, or a promised date that passed without payment.
- **Ledger mistake detection** — duplicate memo numbers, duplicate entry
  ids, unknown customers, future-dated entries, the same phone on two
  customer pages, customers with no phone, overpayments held as advance.
- **Concentration and estimate** — top-customer and top-5 share of
  outstanding, plus an expected-collectable estimate from explicit,
  configurable recovery rates (an estimate, never a promise).
- **Collection queue** — debtors ranked by age-weighted risk, with
  ready-to-review reminder drafts in English and Bangla. Phone numbers
  are masked in every output.
- **Text, JSON and CSV output**, and a `--strict` exit code so a
  scheduler can alert when serious dues exist.

## Architecture

<p align="center">
  <img src="assets/architecture.svg" alt="Architecture" width="100%">
</p>

`customers.csv` and `entries.csv` are parsed into typed records,
validated, then settled customer-by-customer with FIFO allocation.
Aging, flags, verdicts and the collection score are derived from the
open credits; the CLI renders text, JSON or CSV from the same result.

## Quick start

Requires Python 3.9+. Clone the repository, then run the bundled
fictional example:

```bash
git clone https://github.com/abusamet/baki-khata-guard.git
cd baki-khata-guard
python -m baki_khata_guard audit \
  --customers examples/customers.csv \
  --entries examples/entries.csv \
  --as-of 2026-12-27 --shop-name "Mayer Doa Store"
```

Verified output (abridged):

```text
Baki khata audit as of 2026-12-27
Customers: 5  Owing: 4  Outstanding: tk 8,800.00  Advance held: tk 500.00
Aging:
  not yet due            tk 4,400.00
  over 90 days overdue   tk 4,400.00
Expected collectable (estimate): tk 5,500.00  Provision (estimate): tk 3,300.00

Customers (collection priority order):
  [SERIOUS_OVERDUE] C02 Fatema Begum 018****002 owes tk 3,200.00 106.7% of limit, oldest 98d overdue
  [OVER_LIMIT] C03 Karim Sheikh 019****003 owes tk 2,600.00 130.0% of limit
  [WITHIN_TERMS] C01 Rahim Uddin 017****001 owes tk 1,800.00 36.0% of limit
  [ADVANCE_HELD] C04 Nasrin Akter 016****004 owes tk 0.00 0.0% of limit
```

Machine-readable output and strict mode for automation:

```bash
python -m baki_khata_guard audit --customers examples/customers.csv \
  --entries examples/entries.csv --as-of 2026-12-27 --format json
python -m baki_khata_guard audit --customers examples/customers.csv \
  --entries examples/entries.csv --as-of 2026-12-27 --format csv
python -m baki_khata_guard audit --customers examples/customers.csv \
  --entries examples/entries.csv --as-of 2026-12-27 --strict   # exits 1 here
```

Run the tests:

```bash
python -m unittest discover -s tests -v
```

## Input format

`customers.csv` — one row per credit customer:

```csv
customer_id,name,phone,credit_limit,terms_days,last_promise_date,status
C01,Rahim Uddin,01711000001,5000,30,,active
```

`entries.csv` — one row per credit sale or settlement. `type` is one of
`credit`, `payment`, `return`, `writeoff`. `due_date` is optional; when
empty it is the entry date plus the customer's `terms_days`.

```csv
entry_id,customer_id,date,type,amount,memo_no,method,due_date
E01,C01,2026-11-01,credit,2400,M-101,,
E03,C01,2026-12-15,payment,2400,,bkash,
```

Verdicts, most serious first: `SERIOUS_OVERDUE`, `OVER_LIMIT`,
`DORMANT_RISK`, `OVERDUE`, `WITHIN_TERMS`, `ADVANCE_HELD`, `CLEAR`.

Library use:

```python
from datetime import date
from baki_khata_guard import audit_from_csv

result = audit_from_csv(customers_csv_text, entries_csv_text, date(2026, 12, 27))
print(result.summary["total_outstanding"])
for debtor in result.queue:
    print(debtor.customer.name, debtor.outstanding, debtor.verdict)
```

## Agentic prompts and automation

- [`prompts/system_agent.md`](prompts/system_agent.md) — a system prompt
  that turns the JSON audit into a polite, queue-ordered collection
  plan without inventing numbers or unmasking phones.
- [`prompts/automation_workflow.md`](prompts/automation_workflow.md) — a
  weekly review routine a shop owner (or an approved agent) can repeat,
  including the guardrail that a human reviews and sends every draft.

## Honest limitations

- This is an auditor, not a khata app: it does not record sales, send
  SMS, or sync anywhere. Pair it with whatever you already record in.
- Recovery rates behind the collectable estimate are configurable
  defaults, not measured Bangladeshi collection statistics.
- It trusts your CSV. A credit sale never written down cannot be aged.
- Amounts are plain taka numbers; there is no interest, VAT or
  multi-currency handling, because neighbourhood baki has none.

## Roadmap

- Optional statement export per customer for dispute conversations.
- Month-over-month bucket movement from two audit JSON files.
- Bangla-digit amounts in CSV input.

## Contributing

Issues and pull requests are welcome. Please add a test for any rule
change and keep sample data obviously fictional. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT — Copyright (c) 2026 Abu Samet Ibna Haque. See [LICENSE](LICENSE).
