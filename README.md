# Inventory Agent

## Stage 2: deterministic Python tools

`src/inventory_agent/` contains `InventoryService`, credential loading and an explicit
14-tool LangChain `StructuredTool` allowlist. Python reads through the fixed,
scenario-scoped `public.inventory_snapshot()` RPC; it does not expose the private
`inventory` schema. Writes use the existing validated order and decision RPCs. The new
snapshot migration is recorded with its returned version in the migration table. No
model is created or bound in the Stage 2 notebook.

Run locally with Python 3.12:

```powershell
python -m pip install -e ".[test]"
$env:PYTHONPATH = "src"
python -m unittest discover -s tests/unit -v
```

Set `SUPABASE_URL` and `SUPABASE_KEY` in the environment or Colab Secrets. Do not put
their values in notebooks or source. PostgreSQL integration checks are opt-in and require
an explicitly named disposable/test database in `TEST_DATABASE_URL` plus
`RUN_POSTGRES_INTEGRATION=1`; they never fall back to the app connection. See
`notebooks/stage2_inventory_tools.ipynb` for tool setup and operator-only reset/clock/
receipt utilities. Analysis uses a 25% annual holding rate, 90 calendar days (missing
days count as zero), and 366-day stockout projection. Excluding an annotated daily row
removes all its ordinary sales too while retaining the 90-day denominator. The planner
is an urgency-first heuristic, not a global optimizer; lead overrides affect analysis
only and do not alter supplier master data.

A multi-stage exercise in reliable, tool-using inventory planning. The agent interprets requests and coordinates tools; deterministic Python owns arithmetic and heuristics, while PostgreSQL owns durable state and enforces constraints under locks. LangGraph checkpoints conversation state through `PostgresSaver` in the separate `inventory_checkpoints` schema.

## Architecture

1. **Database foundation:** Supabase migrations create inventory data, safe RPC entry points and a dedicated checkpoint schema. RPCs validate constraints and use transactions/row locks for stock, budget and order changes.
2. **Deterministic tools:** Python tools calculate reorder quantities, risk, prioritization and budget checks reproducibly. Unit tests cover arithmetic; opt-in PostgreSQL integration tests require an isolated `TEST_DATABASE_URL` and refuse to run against the configured application database.
3. **Tool notebook:** `notebooks/stage2_inventory_tools.ipynb` configures the deterministic Stage 2 service and exposes 13 typed tools.
4. **Agent notebooks:** `notebooks/stage3_inventory_agent.ipynb` preserves the original Stage 3 notebook. `notebooks/stage4_inventory_agent.ipynb` is the separate extended notebook generated from the matching Python sources; it uses the same `open_agent`, thread helpers, 14 validated model tools, graph, and `PostgresSaver` as the browser UI. Reset, clock advancement, and receipt remain operator controls. Stage 5 adds daily sales and seeded supplier notes as the clock advances, arrival-aware planning, and model-facing cancellation for eligible orders. See [`docs/stage4-scenarios.md`](docs/stage4-scenarios.md) and [`docs/stage5-run-log.md`](docs/stage5-run-log.md). Outputs are transient and must not be saved or committed.

## Stage 1: Supabase inventory database

The migrations in `supabase/migrations/` were applied to the explicitly selected
`inventory-agent-exercise` Supabase project (`<your-project-ref>`). Each filename
starts with the version returned by Supabase; the mapping is recorded in
`supabase/migrations/README.md`. The older, unapplied SQL drafts are archived under
`supabase/drafts/legacy_unapplied/` and are not part of the active migration path.

The schema separates demo inventory data (`inventory`) from durable LangGraph state
(`inventory_checkpoints`). It seeds four suppliers, twelve active SKUs, eighteen
supplier offers, five scenario messages, and 2,160 daily sales records. The five
scenarios have explicit SKU scopes. The simulation starts on March 1, 2026, with a
March 15 deadline and a shared $20,000 USD budget. The February 14 pen anomaly is
annotated as a one-off. Checkpoint DDL is frozen for
`langgraph-checkpoint-postgres==3.2.1`, which is pinned with LangGraph in the notebook.

The `public` schema exposes seven narrow `public.inventory_*` RPCs to `service_role`; they are
security-invoker functions. Demo and checkpoint tables have RLS enabled and forced,
with no `anon` or `authenticated` privileges. Reset and clock/receipt operations are
operator controls, separate from any model tool list. The model is not given arbitrary
SQL execution. Order drafts compute prices in SQL, serialize through the singleton
demo-state row, reserve budget and cumulative SKU caps, and support idempotent send
and receipt.

### Stage 1 checks

The read-only sanity queries are in `supabase/drafts/stage1_sanity.sql`; transactional
negative and idempotency checks are in `supabase/drafts/stage1_validation.sql`. They
were run against the selected project. Results:

- 4 suppliers; 12 active SKUs; 18 supplier offers; 6 SKUs with two suppliers.
- 2,160 daily sales rows; one annotated February 14 pen outlier; 5 scenario messages.
- Paper starts at 160 units with 40 safety-stock units; budget and dates match the fixture.
- All 17 demo/checkpoint tables have RLS enabled and forced. `anon` and
  `authenticated` cannot read them; `service_role` can.
- All six public RPCs are security-invoker functions. Only `service_role` can execute
  them. Validation covered duplicate/fractional lines, client-supplied prices, MOQ/pack
  rules, supplier minimums, split-order caps, shared-budget limits, idempotency, and
  simulated sending/receipt; test mutations rolled back.
- Example totals: combined Desk Essentials order $620 versus $750 split across three
  orders; Tech toner 100 costs $11,430 and chairs 50 cost $8,580, totaling $20,010.
- Security advisor reports only the expected informational “RLS enabled, no policy”
  notices (default-deny with no grants). Health advisor is clear. Performance advisor
  foreign-key findings were fixed with the fourth migration. Its unused-index notices
  cover the three checkpoint-package indexes and five newly added foreign-key indexes;
  those paths are not yet exercised by application traffic.

## Repository map

```text
supabase/migrations/          inventory and inventory_checkpoints schemas/RPCs
src/inventory_agent/          deterministic calculations and safe tool helpers
tests/unit/                   isolated deterministic tests
tests/integration/            opt-in PostgreSQL RPC tests
notebooks/stage3_inventory_agent.ipynb  Original Stage 3 Colab agent
notebooks/stage4_inventory_agent.ipynb  Separate extended Colab agent
scripts/build_stage3_notebook.py  Regenerate the original Stage 3 notebook
scripts/build_stage4_notebook.py  Regenerate the separate Stage 4 notebook
src/inventory_agent/stage3.py  Explicit graph wiring and safe trace rendering
docs/scenarios.md             scenario steps and evaluation rules
prompt.md                     exercise requirements and ground rules
```

## Run in Google Colab

Open `notebooks/stage4_inventory_agent.ipynb` from this repository in Google Colab (GitHub URL or upload). Add the five values below in **Colab Secrets**, enable notebook access to them, then run setup cells in order. The database URI must use the Supabase **session pooler**, port `5432`, SSL, and a URL-encoded password. `SUPABASE_KEY` is a secret/service-role key: keep it only in Colab Secrets/environment variables. Never paste credentials into cells or outputs, commit them, or save scenario outputs in the notebook. Clear all outputs before committing.

To open the browser UI from Colab, run the **Launch the Gradio UI in Colab** cell after **Open the shared agent runtime**. It prints an authenticated share URL and keeps the launch cell running while the server is available. Open the fresh URL for that run; it may change after restart. Keep the temporary password private and clear the output before saving the notebook. Stop the launch cell before closing the database connection.

Required names: `OPENAI_API_KEY`, `OPENAI_MODEL`, `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_DB_URI`. Environment variables with the same names are accepted as a fallback. Configure a model that supports tool calling; the notebook validates this before scenario runs and avoids unsupported sampling arguments.

## Browser UI

Install the browser UI and test dependencies with `python -m pip install -e ".[ui,test]"`, then set `OPENAI_API_KEY`, `OPENAI_MODEL`, `SUPABASE_URL`, `SUPABASE_KEY`, and `SUPABASE_DB_URI` in the process environment. Start the local-only Gradio page with `python -m inventory_agent.ui` (or set `PYTHONPATH=src` when running from a checkout without an editable install). The UI reads the same Supabase snapshot and `inventory_checkpoints` thread state as the notebook. Its `thread_id` URL parameter keeps the selected conversation across reloads; use **Start new thread** for a separate conversation.

The Manager controls reset a selected scenario or advance the shared clock. These are human-only controls and are not included in the 14 model tools. Keep one active UI/notebook session per project because the scenario, budget, and clock are shared. The UI does not collect credentials in browser fields and binds to `127.0.0.1` by default.

The deterministic supplier-message seed defaults to `20260301` in
`src/inventory_agent/manager.py`. Pass `seed=<integer>` to the manager-only
`advance_clock` helper to replay a comparison with another signed 32-bit seed.

## Local development

Install Stage 2–5 dependencies with `pip install -e ".[ui,test]"` and run unit tests with `python -m pytest -q`. For PostgreSQL integration tests, explicitly set `TEST_DATABASE_URL` to a disposable test database with the migrations applied and `RUN_POSTGRES_INTEGRATION=1`; these tests never fall back to `SUPABASE_DB_URI`. Regenerate the separate extended notebook from source with Python 3.12: `python scripts/build_stage4_notebook.py`.

Do not commit credentials, private connection strings, generated logs, or notebook outputs. The notebook is committed with empty outputs and `execution_count: null`.
