# Inventory Agent

A four-stage exercise in reliable, tool-using inventory planning. The agent interprets requests and coordinates tools; deterministic Python owns arithmetic and heuristics, while PostgreSQL owns durable state and enforces constraints under locks. LangGraph checkpoints conversation state through `PostgresSaver` in the separate `inventory_checkpoints` schema.

## Architecture

1. **Database foundation:** Supabase migrations create inventory data, safe RPC entry points and a dedicated checkpoint schema. RPCs validate constraints and use transactions/row locks for stock, budget and order changes.
2. **Deterministic tools:** Python tools calculate reorder quantities, risk, prioritization and budget checks reproducibly. Unit tests cover arithmetic; opt-in PostgreSQL integration tests require an isolated `TEST_DATABASE_URL` and refuse to run against the configured application database.
3. **Agent notebook:** `notebooks/inventory_agent.ipynb` builds an explicit LangGraph (`MessagesState`, `StateGraph`, tool node/condition) and connects to PostgresSaver. Only 13 inventory tools are exposed to the model. Reset and receive-due are operator controls, never model tools.
4. **Evaluation:** Run the five documented scenarios: Disruption, Anomaly, Consolidation, Budget and Injection. Review decisions and tool traces; outputs are transient and must not be saved in the notebook or committed.

## Repository map

```text
supabase/migrations/          inventory and inventory_checkpoints schemas/RPCs
src/inventory_agent/          deterministic calculations and safe tool helpers
tests/unit/                   isolated deterministic tests
tests/integration/            opt-in PostgreSQL RPC tests
notebooks/inventory_agent.ipynb  Colab runnable LangGraph agent
docs/scenarios.md             scenario steps and evaluation rules
prompt.md                     exercise requirements and ground rules
```

## Run in Google Colab

Open `notebooks/inventory_agent.ipynb` from this repository in Google Colab (GitHub URL or upload). Add the five values below in **Colab Secrets**, enable notebook access to them, then run cells in order. The database URI must use the Supabase **session pooler**, port `5432`, SSL, and a URL-encoded password. `SUPABASE_KEY` is a secret/service-role key: keep it only in Colab Secrets/environment variables. Never paste credentials into cells or outputs, commit them, or save scenario outputs in the notebook. Clear all outputs before committing.

Required names: `OPENAI_API_KEY`, `OPENAI_MODEL`, `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_DB_URI`. Environment variables with the same names are accepted as a fallback. Configure a model that supports tool calling; the notebook validates this before scenario runs and avoids unsupported sampling arguments.

## Local development

Install the package with `pip install -e .` and run unit tests with `python -m unittest discover -s tests/unit`. For PostgreSQL integration tests, point `TEST_DATABASE_URL` at a disposable isolated test database with migrations applied; tests verify database identity and will not use `SUPABASE_DB_URI` as a fallback. Never use production data for tests.

Do not commit credentials, private connection strings, generated logs, or notebook outputs. The notebook is committed with empty outputs and `execution_count: null`.
