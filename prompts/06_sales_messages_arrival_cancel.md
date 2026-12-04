Implement the next four requirements on the current git branch of this repository (`inventory-agent-exercise`), building on the existing codebase, migrations, tools, Gradio UI, and tests.

Context & Rules
- Work in the current git branch (`inventory-agent-exercise`) using placeholders like `<your-project-ref>` in docs/comments—never real keys, secrets, or database passwords.
- Every database schema, function, or data-rule change must be added as a new numbered SQL migration file rather than editing earlier migrations in place.
- Never expose arbitrary SQL to the model.
- Never expose resetting a scenario or moving the simulated clock as tools to the model.
- After completing the changes, run `python -m pytest -q`, regenerate the notebook as required by the repository workflow, and validate the notebook (with no outputs/secrets left behind).
- Save this prompt to `prompts/06_sales_messages_arrival_cancel.md` if it does not already exist.

1. Sales Continue Over Time
- Inspect the seed, order receipt, stockout, and demand code.
- Advancing time sells each day before the new clock date, with due deliveries first, weekly demand, nonnegative stock, and unmet demand recorded.
- Include generated sales in the rolling 90-day estimate.
- Add tests for March 1→8, March 8→10, due-date sales, after March 15, and March 10 demand estimate. Record changed demos/tests in a run log.

2. Random Supplier Messages
- Clock advancement produces deterministic-seed supplier messages dated within the advanced range.
- Messages do not mutate supplier master data. Delay notices flow through effective lead-time options; messages remain untrusted input.
- Test reproducibility, dates, override flow, non-mutation, and prompt-injection handling. Document seed configuration.

3. Orders Count From Arrival
- Future draft/sent orders count toward coverage only on arrival dates. Update reorder point and order planning accordingly.
- Test early stockout before March 12 delivery, low-budget deadline warnings for March 12 and post-deadline arrivals, and unchanged no-order disruption output (520 West units / $2,937).

4. Cancel Orders & System Message
- Add a safe model-facing order cancellation tool and supporting migration/RPC if needed.
- Do not expose SQL, keys, budget overrides, or quantity-cap overrides.
- Update system instructions for cancellation after delays, evidence-based supplier selection, and untrusted external messages.
- Test delayed-order cancellation and model-tool schema/security.
