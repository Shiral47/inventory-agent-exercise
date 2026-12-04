# Exercise 5: Browser-Based Gradio UI

Add a browser-based Gradio UI for the inventory agent while keeping all existing exercise rules and behavior intact.

## Context and constraints

- Work on the current branch of the `inventory-agent-exercise` repository.
- Reuse existing Supabase configuration. Never hardcode real keys, project references, or database passwords; use `<your-project-ref>` in documentation and comments.
- Never expose scenario reset or simulated-clock movement as model tools.
- Never expose arbitrary SQL to the model.
- Load `OPENAI_API_KEY`, `OPENAI_MODEL`, `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_DB_URI`, and similar secrets only from environment variables or Colab Secrets, never from Gradio fields.
- Put any database changes in a new migration file.
- Save this prompt as `prompts/05_gradio_ui.md` if it does not already exist.

## Requirements

1. **Shared agent and state:** Reuse the existing `open_agent`, `new_thread_id`, `turn_config`, and `run_turn` entrypoints, graph, tools, checkpointer, and Supabase database so the UI uses the same agent as the notebook. Extract or reuse notebook scenario-reset and simulated-clock logic in Python modules.
2. **Conversation continuity:** Persist the active `thread_id` in the browser URL or lightweight state so reloading restores the same checkpointed message history. Provide a clear way to start a new thread.
3. **Human-only manager controls:** Let a manager select and reset a scenario and move the simulated clock forward. Keep both actions outside the model tool list.
4. **Live state:** Display the simulated date, remaining budget as currency/Decimal, and current-run orders. Refresh after every agent turn, reset, and clock advance. Show an in-progress indicator while the agent calls tools.
5. **Tests and notebook:** Add tests for UI state helpers, thread persistence/reload, manager reset/clock, readouts, and model-tool boundaries. Run `python -m pytest -q`, regenerate the notebook using the repository workflow, and validate it with no secrets or outputs.
