# Automation workflow: weekly baki review

A repeatable weekly routine for a shop owner, or for an AI agent acting
with the owner's approval at each send step.

## Every Saturday (or the shop's slow day)

1. Export or update `customers.csv` and `entries.csv` from the khata /
   spreadsheet. One row per credit sale and per payment; memo number on
   every credit row.
2. Run the audit:

   ```bash
   python -m baki_khata_guard audit \
     --customers customers.csv --entries entries.csv \
     --as-of 2026-12-27 --format json --shop-name "Your Shop Name" \
     > audit.json
   ```

3. Fix every item in `issues` first (duplicate memo, two pages for one
   phone, missing phone). Re-run until the ledger is clean.
4. Work `collection_queue` top-down. Send the Bangla draft to the first
   five customers only; more than that in one day reads as pressure.
5. Record any promised date in `last_promise_date` so next week's run
   flags broken promises automatically.
6. Stop new baki for `OVER_LIMIT` customers until they pay below the
   limit; print the previous due on their next cash bill.
7. Watch the aging buckets week to week: money moving from `1_30` to
   `31_60` is the early-warning signal, long before `over_90`.

## Guardrails

- The tool never sends messages. A human reviews and sends each draft.
- Keep the CSV files private: they contain customer names and dues.
  Outputs mask phone numbers, but treat exports as shop-confidential.
- `--strict` exits non-zero when a serious overdue or over-limit
  customer exists, so a scheduler can alert instead of staying silent.
