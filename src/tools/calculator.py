"""Safe calculator tool."""

from __future__ import annotations

import ast
import operator
from .base import BaseTool


class CalculatorTool(BaseTool):
    name = "calculator"
    description = "Evaluate a mathematical expression safely. Supports +, -, *, /, **, (), and basic functions."
    parameters = {
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "Math expression, e.g. '2 + 3 * (4 ** 2)'",
            },
        },
        "required": ["expression"],
    }

    _ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Pow: operator.pow,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
        ast.Mod: operator.mod,
    }

    def _eval(self, node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.BinOp):
            return self._ops[type(node.op)](self._eval(node.left), self._eval(node.right))
        if isinstance(node, ast.UnaryOp):
            return self._ops[type(node.op)](self._eval(node.operand))
        if isinstance(node, ast.Expression):
            return self._eval(node.body)
        raise ValueError(f"Unsupported expression node: {type(node)}")

    async def execute(self, expression: str) -> str:
        try:
            tree = ast.parse(expression, mode="eval")
            result = self._eval(tree)
            return str(result)
        except Exception as e:
            return f"Calculation error: {e}"
