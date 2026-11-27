from __future__ import annotations

import unittest
import json
import sys
import types
from pathlib import Path

from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool

NOTEBOOK_PATH = Path(__file__).resolve().parents[2] / "notebooks" / "stage3_inventory_agent.ipynb"
NOTEBOOK = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
INLINE_MODULE = types.ModuleType("stage3_notebook_inline")
sys.modules[INLINE_MODULE.__name__] = INLINE_MODULE
INLINE_NAMESPACE = INLINE_MODULE.__dict__
inline_cells = [
    "".join(cell["source"])
    for cell in NOTEBOOK["cells"]
    if cell["cell_type"] == "code"
]
module_sources = [
    next(source for source in inline_cells if marker in source)
    for marker in ("def eoq_raw", "class InventoryService:", "def create_model_tools(", "def build_inventory_graph(")
]
for index, source in enumerate(module_sources):
    exec(compile(source, f"{NOTEBOOK_PATH}#inline-module-{index}", "exec"), INLINE_NAMESPACE)
build_inventory_graph = INLINE_NAMESPACE["build_inventory_graph"]
render_trace = INLINE_NAMESPACE["render_trace"]


class ScriptedModel:
    def __init__(self):
        self.round = 0

    def bind_tools(self, tools, **kwargs):
        self.tools = tools
        return self

    def invoke(self, messages):
        self.round += 1
        if self.round == 1:
            return AIMessage(content="", tool_calls=[{
                "name": "tool_0", "args": {}, "id": "test-call-1", "type": "tool_call",
            }])
        return AIMessage(content="Inventory check completed: 12 items.")


class Stage3GraphTests(unittest.TestCase):
    def test_inline_graph_runs_scripted_tool_and_returns_message(self):
        calls = []
        tools = [
            StructuredTool.from_function(
                func=(lambda i=i: calls.append(i) or {"count": 12}),
                name=f"tool_{i}", description="Scripted offline tool.",
            )
            for i in range(13)
        ]
        graph = build_inventory_graph(ScriptedModel(), tools)
        result = graph.invoke({"messages": [("user", "Check inventory.")]},
                              {"recursion_limit": 30})
        self.assertEqual(calls, [0])
        self.assertTrue(any(getattr(m, "type", "") == "tool" for m in result["messages"]))
        self.assertEqual(result["messages"][-1].content, "Inventory check completed: 12 items.")
        trace = []
        render_trace(result["messages"], trace.append)
        self.assertTrue(any(line.startswith("ASSISTANT TOOL CALL tool_0") for line in trace))
        self.assertTrue(any(line.startswith("TOOL RESULT tool_0") for line in trace))


if __name__ == "__main__":
    unittest.main()
