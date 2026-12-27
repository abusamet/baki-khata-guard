# Changelog

## v0.1.0 - 2026-12-27

- Initial release by Abu Samet Ibna Haque.
- Offline baki khata audit from two CSV files: FIFO (oldest-due-first)
  payment allocation, five aging buckets, credit-limit utilisation,
  dormant-debtor and broken-promise flags, duplicate memo / duplicate
  phone / unknown-customer ledger checks, advance-held detection,
  concentration shares, configurable recovery-rate estimate, and a
  prioritised collection queue with English/Bangla reminder drafts.
- Text, JSON and CSV output; `--strict` exit code for automation.
