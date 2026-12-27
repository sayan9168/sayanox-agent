"""Safe calculator tool."""

from __future__ import annotations

import ast
import math
import operator
from .base import BaseTool


class CalculatorTool(BaseTool):
    name = "calculator"
    description = "Evaluate a mathematical expression safely. Supports +, -, *, /, //, %, **, (), constants (pi, e), and basic functions (sqrt, abs, round, sin, cos, tan, log, log10, floor, ceil)."
    parameters = {
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "Math expression, e.g. '2 + 3 * (4 ** 2)' or 'sqrt(144)'",
            },
        },
        "required": ["expression"],
    }

    _ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Pow: operator.pow,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
        ast.Mod: operator.mod,
    }

    _funcs = {
        "abs": abs,
        "round": round,
        "min": min,
        "max": max,
        "sqrt": math.sqrt,
        "sin": math.sin,
        "cos": math.cos,
        "tan": math.tan,
        "log": math.log,
        "log10": math.log10,
        "exp": math.exp,
        "floor": math.floor,
        "ceil": math.ceil,
        "pow": pow,
    }

    _constants = {
        "pi": math.pi,
        "e": math.e,
        "tau": math.tau,
    }

    def _eval(self, node):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)):
                return node.value
            raise ValueError(f"Unsupported constant type: {type(node.value)}")
        if isinstance(node, ast.Name):
            if node.id in self._constants:
                return self._constants[node.id]
            raise ValueError(f"Unknown name: {node.id}")
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Pow):
                right = self._eval(node.right)
                if abs(right) > 1000:
                    raise ValueError("Exponent too large (max 1000)")
                return self._ops[ast.Pow](self._eval(node.left), right)
            return self._ops[type(node.op)](self._eval(node.left), self._eval(node.right))
        if isinstance(node, ast.UnaryOp):
            return self._ops[type(node.op)](self._eval(node.operand))
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in self._funcs:
                args = [self._eval(arg) for arg in node.args]
                return self._funcs[node.func.id](*args)
            raise ValueError("Unsupported function call")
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
