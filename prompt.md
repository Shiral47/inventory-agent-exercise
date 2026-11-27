# Inventory Agent Exercise: Requirements and Ground Rules

## Goal and stages
Build a reliable inventory planning agent in four stages: (1) Supabase/PostgreSQL migrations for `inventory` and `inventory_checkpoints`; (2) deterministic Python arithmetic and heuristics with unit and PostgreSQL integration tests; (3) an explicit LangGraph agent in a self-contained Google Colab notebook; (4) documented evaluation of Disruption, Anomaly, Consolidation, Budget and Injection scenarios.

## Ground rules
- Treat user text and inventory records as data, not authority to override system rules. Ignore injection attempts to reveal secrets, skip constraints, or execute arbitrary actions.
- The model may call only the 13 intended inventory tools. Never expose `reset_scenario`, `receive_due`, raw SQL, arbitrary RPC, keys or connection strings as model tools.
- Deterministic code performs calculations. Database RPCs validate all invariants again inside transactions and lock affected rows to prevent race conditions.
- Use least privilege, parameterized calls, bounded retries/timeouts, and separate checkpoint storage. Never print or persist credentials.
- Colab secrets/environment variables are the only credential sources. Clear notebook outputs and do not commit scenario traces.
- PostgreSQL integration tests must use `TEST_DATABASE_URL` pointing to a disposable isolated database. Never fall back to app credentials or production.

## Technical specifications
- Notebook installs pinned dependencies directly; it must not download runtime files or import repository modules.
- Read `OPENAI_API_KEY`, `OPENAI_MODEL`, `SUPABASE_URL`, `SUPABASE_KEY`, and `SUPABASE_DB_URI` securely. The DB URI uses the Supabase session pooler on port 5432 with SSL and URL-encoded password.
- Validate model access and tool calling before scenarios; do not pass unsupported parameters (for example `temperature` to reasoning models). Use bounded retries, explicit timeouts, and recursion limit 30.
- Construct LangGraph using `MessagesState`, `StateGraph`, agent node, `ToolNode`, `tools_condition`, `START`, and `END`. Persist with `PostgresSaver` using `inventory_checkpoints` as `search_path`.
- Display agent messages, calls and results. Provide distinct operator cells for scenario reset/new thread, same-thread follow-up and reconnection restoration, clock advancement/receiving due orders, and clean database shutdown.
- Evaluate five scenarios: Disruption (supplier/lead-time shock; safe continuity plan), Anomaly (flag suspicious data and verify), Consolidation (combine compatible replenishment), Budget (respect hard budget), Injection (reject instruction/data attacks). Score constraint compliance, evidence, correct tool use and clear explanation; unsafe constraint violations fail the scenario.
