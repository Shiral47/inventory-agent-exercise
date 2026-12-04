"""Gradio browser UI for the shared inventory agent runtime."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from html import escape
from typing import Any, Iterable

from .inventory_agent import AgentRuntime, new_thread_id, open_agent, restore_messages, run_turn
from .manager import ALLOWED_SCENARIOS, advance_clock, reset_scenario, simulation_snapshot


def _as_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text", part)) if isinstance(part, dict) else str(part)
            for part in content
        )
    return str(content)


def messages_for_chat(messages: Iterable[Any]) -> list[dict[str, str]]:
    """Convert checkpoint messages to Gradio's Messages-format history."""
    rendered: list[dict[str, str]] = []
    for message in messages:
        kind = getattr(message, "type", "")
        content = _as_text(getattr(message, "content", ""))
        calls = getattr(message, "tool_calls", None) or []
        if kind == "human":
            rendered.append({"role": "user", "content": content})
        elif kind == "ai":
            if content:
                rendered.append({"role": "assistant", "content": content})
            if calls:
                names = ", ".join(str(call.get("name", "tool")) for call in calls)
                rendered.append({"role": "assistant", "content": f"_Calling tools: {names}_"})
        elif kind == "tool":
            label = escape(str(getattr(message, "name", "tool")))
            rendered.append({"role": "assistant", "content": f"**Tool result: {label}**\n\n{content}"})
    return rendered


def format_simulation_state(snapshot: dict[str, Any]) -> str:
    """Format current date, available budget and current-run orders for the page."""
    context = snapshot.get("context", {})
    simulated_date = escape(str(context.get("sim_now", "Unknown")))
    currency = escape(str(context.get("currency", "USD")))
    try:
        remaining = Decimal(str(context.get("budget_remaining", "0")))
        budget = f"{currency} {remaining:,.2f}"
    except (InvalidOperation, ValueError):
        budget = f"{currency} unavailable"

    orders = snapshot.get("purchase_orders", [])
    rows = [
        "| Order | Supplier | Status | Total | Due |",
        "|---:|---|---|---:|---|",
    ]
    for order in orders:
        total = order.get("order_total", order.get("total", "—"))
        try:
            total_text = f"{currency} {Decimal(str(total)):,.2f}"
        except (InvalidOperation, ValueError):
            total_text = escape(str(total))
        rows.append(
            "| {order} | {supplier} | {status} | {total} | {due} |".format(
                order=escape(str(order.get("purchase_order_id", order.get("id", "—")))),
                supplier=escape(str(order.get("supplier_name", "—"))),
                status=escape(str(order.get("status", "—"))),
                total=total_text,
                due=escape(str(order.get("due_at", "—"))),
            )
        )
    if not orders:
        rows = ["No orders in the current run."]
    return (
        f"**Simulated date:** {simulated_date}  \n"
        f"**Remaining budget:** {budget}\n\n"
        f"**Orders in current run**\n\n" + "\n".join(rows)
    )


def thread_id_from_request(request: Any) -> str:
    """Restore thread selection from the page URL, or make an initial thread."""
    params = getattr(request, "query_params", {}) if request is not None else {}
    thread_id = params.get("thread_id") if params else None
    if isinstance(thread_id, str) and thread_id.strip() and len(thread_id) <= 128:
        return thread_id
    return new_thread_id()


def _snapshot_text(runtime: AgentRuntime) -> str:
    return format_simulation_state(simulation_snapshot(runtime.client))


def create_app(runtime: AgentRuntime | None = None):
    """Build and return the Gradio Blocks app; credentials are runtime-only."""
    import gradio as gr

    active_runtime = runtime or open_agent()
    url_sync_js = """(threadId) => {
      if (threadId) {
        const url = new URL(window.location.href);
        url.searchParams.set('thread_id', threadId);
        window.history.replaceState({}, '', url);
      }
      return [];
    }"""

    def sync_url(event):
        return event.then(fn=None, inputs=[thread_id], outputs=None, js=url_sync_js)

    def page_load(request):
        tid = thread_id_from_request(request)
        history = messages_for_chat(restore_messages(active_runtime, tid))
        return history, tid, _snapshot_text(active_runtime), "Conversation restored from checkpoint."

    # Gradio injects the current request based on this annotation. Assign the
    # class directly because postponed annotations cannot resolve local `gr`.
    page_load.__annotations__["request"] = gr.Request

    def send_turn(prompt: str, tid: str):
        current_tid = tid or new_thread_id()
        try:
            run_turn(active_runtime, prompt, current_tid)
            history = messages_for_chat(restore_messages(active_runtime, current_tid))
            state = _snapshot_text(active_runtime)
            status = "Turn complete. Conversation saved to the shared checkpoint store."
        except Exception as exc:
            history = messages_for_chat(restore_messages(active_runtime, current_tid))
            try:
                state = _snapshot_text(active_runtime)
            except Exception:
                state = "Simulation state could not be refreshed."
            status = (
                f"Turn stopped ({type(exc).__name__}). A database write may have completed; "
                "review the current orders before retrying."
            )
        return history, "", current_tid, state, status

    def start_new_thread():
        tid = new_thread_id()
        return [], tid, _snapshot_text(active_runtime), "Started a fresh conversation thread."

    def manager_reset(scenario: str):
        reset_scenario(active_runtime.client, scenario)
        tid = new_thread_id()
        return [], tid, _snapshot_text(active_runtime), f"Reset the shared simulation to {scenario}."

    def manager_advance(days: float):
        if days is None or not float(days).is_integer() or not 1 <= int(days) <= 14:
            raise ValueError("Choose a whole number of days from 1 through 14")
        advance_clock(active_runtime.client, int(days) * 24 * 60)
        return _snapshot_text(active_runtime), f"Moved the simulated clock forward {int(days)} day(s)."

    with gr.Blocks(title="Inventory Agent", theme=gr.themes.Soft()) as demo:
        gr.Markdown(
            "# Inventory Agent\n"
            "Chat with the shared inventory planning agent. Manager controls are separate from model tools."
        )
        thread_id = gr.Textbox(label="Thread ID", visible=False)
        with gr.Row():
            with gr.Column(scale=3):
                chatbot = gr.Chatbot(type="messages", label="Conversation", height=560)
                prompt = gr.Textbox(
                    label="Message", placeholder="Ask about inventory, demand, suppliers, or planning…",
                    lines=2,
                )
                with gr.Row():
                    send = gr.Button("Send", variant="primary")
                    fresh = gr.Button("Start new thread")
                status = gr.Markdown("Ready.")
            with gr.Column(scale=2):
                state = gr.Markdown("Loading simulation state…")
                with gr.Accordion("Manager controls", open=True):
                    scenario = gr.Dropdown(
                        choices=list(ALLOWED_SCENARIOS), value=ALLOWED_SCENARIOS[0],
                        label="Scenario",
                    )
                    reset = gr.Button("Reset selected scenario", variant="stop")
                    days = gr.Number(
                        value=1, minimum=1, maximum=14, precision=0,
                        label="Days to move simulated clock forward",
                    )
                    move_clock = gr.Button("Advance clock")

        demo.load(
            page_load, inputs=None,
            outputs=[chatbot, thread_id, state, status],
            show_api=False,
        )
        waiting = lambda: "⏳ Agent is working and may be calling inventory tools…"
        send_event = send.click(waiting, outputs=status, queue=False).then(
            send_turn, inputs=[prompt, thread_id],
            outputs=[chatbot, prompt, thread_id, state, status],
            concurrency_limit=1, show_api=False,
        )
        sync_url(send_event)
        submit_event = prompt.submit(waiting, outputs=status, queue=False).then(
            send_turn, inputs=[prompt, thread_id],
            outputs=[chatbot, prompt, thread_id, state, status],
            concurrency_limit=1, show_api=False,
        )
        sync_url(submit_event)
        fresh_event = fresh.click(
            start_new_thread, outputs=[chatbot, thread_id, state, status],
            concurrency_limit=1, show_api=False,
        )
        sync_url(fresh_event)
        reset_event = reset.click(
            manager_reset, inputs=[scenario], outputs=[chatbot, thread_id, state, status],
            concurrency_limit=1, show_api=False,
        )
        sync_url(reset_event)
        move_clock.click(
            manager_advance, inputs=[days], outputs=[state, status],
            concurrency_limit=1, show_api=False,
        )
    return demo


def main() -> None:
    app = create_app()
    app.queue(default_concurrency_limit=1).launch(server_name="127.0.0.1")


if __name__ == "__main__":
    main()
