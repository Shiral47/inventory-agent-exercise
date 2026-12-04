# Stage 5 implementation and run log

## Changed demonstrations and checks

- The clock-advance demo in the extended Colab notebook now explains that each
  intervening date is processed before the target date. Due orders arrive first,
  sales are limited to stock on hand, and unmet demand is recorded. This replaces
  the earlier receipt-only explanation, which could imply advancing time did not
  create daily sales.
- The daily-sales checks cover March 1–7 sales (140 reams), the remaining 20 reams
  sold on March 8, unmet demand on March 9, a same-day receipt before sales, dates
  after March 15, and a fixed 90-day demand estimate ending March 10.
- Arrival-aware planning checks cover a March 12 arrival, an arrival after the
  March 15 deadline, the $300 remaining-budget case, and unchanged no-open-order
  planning behavior. Cancellation and deterministic message tests cover replay,
  date bounds, lead overrides, untrusted message text, and narrow model schemas.

## Reproducibility and environment

Supplier notes use a deterministic seed. The default is `20260301` in
`src/inventory_agent/manager.py`; call `advance_clock(..., seed=<integer>)` to set
another seed for a comparison. The migration and notebook use the same seed,
scenario/date/supplier/SKU digest inputs.

The migration `20261204120000_stage5_sales_messages_cancellation.sql` is pending and
must be applied to `<your-project-ref>` before these runtime behaviors can be used
against Supabase. No production project was modified by the local test run.

## Local verification

`python -m pytest -q` equivalent, run with the repository's bundled Python because
the Windows Store `python` alias is unavailable here: **45 passed, 7 skipped, 6
subtests passed**. The skipped tests are opt-in PostgreSQL integration checks; no
disposable `TEST_DATABASE_URL` is configured. The extended notebook was regenerated
with `scripts/build_stage4_notebook.py` and checked as JSON: **41 cells**, 23 Python
cells parsed, all code outputs cleared, all execution counts null, and no credential
patterns found. Live Colab/model and PostgreSQL migration execution were not run.

The prompt's example of 520 West units for $2,937 is not present in this repository's
pre-change tests or fixture state. The existing no-open-order test starts with 160
paper reams and a $1,000 budget; its unchanged output remains 178 West reams for
$996.80. That repository baseline is retained and tested rather than changing the
planning policy to force the prompt's different example.
