"""Safe AST-based mathematical expression evaluator tool."""

from __future__ import annotations

import ast
import math
import operator
from typing import Any

from langchain_core.tools import tool
from pydantic import BaseModel, Field

_BINARY_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCTIONS: dict[str, Any] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "exp": math.exp,
    "pow": math.pow,
    "floor": math.floor,
    "ceil": math.ceil,
    "factorial": math.factorial,
    "degrees": math.degrees,
    "radians": math.radians,
}

_SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}


def _eval_node(node: ast.AST) -> float | int:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise ValueError(f"Unsupported constant type: {type(node.value).__name__}")

    if isinstance(node, ast.Name):
        if node.id in _SAFE_CONSTANTS:
            return _SAFE_CONSTANTS[node.id]
        raise ValueError(f"Unknown identifier: '{node.id}'")

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _BINARY_OPS:
            raise ValueError(f"Unsupported operator: {op_type.__name__}")
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if op_type is ast.Pow and abs(float(right)) > 1000:
            raise ValueError("Exponent magnitude exceeds safe limit (1000).")
        return _BINARY_OPS[op_type](left, right)

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in _UNARY_OPS:
            raise ValueError(f"Unsupported unary operator: {op_type.__name__}")
        return _UNARY_OPS[op_type](_eval_node(node.operand))

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCTIONS:
            func_name = getattr(node.func, "id", type(node.func).__name__)
            raise ValueError(f"Function '{func_name}' is not permitted.")
        if node.keywords:
            raise ValueError("Keyword arguments are not supported in math expressions.")
        args = [_eval_node(arg) for arg in node.args]
        return _SAFE_FUNCTIONS[node.func.id](*args)

    raise ValueError(f"Unsupported expression syntax: {type(node).__name__}")


def safe_evaluate_math(expression: str) -> float | int:
    """Safely evaluate a mathematical expression without Python eval()."""
    cleaned = expression.strip().replace("^", "**")
    if not cleaned:
        raise ValueError("Expression cannot be empty.")
    tree = ast.parse(cleaned, mode="eval")
    return _eval_node(tree)


class CalculatorInput(BaseModel):
    expression: str = Field(
        ...,
        description=(
            "Mathematical expression to evaluate, e.g. '(1250 * 1.08) / 4', "
            "'sqrt(144) + 2**5', or 'log10(1000)'."
        ),
    )


@tool("calculator", args_schema=CalculatorInput)
def calculator(expression: str) -> str:
    """Evaluate mathematical calculations, percentages, compound growth, trigonometry, and logarithms accurately."""
    try:
        result = safe_evaluate_math(expression)
        if isinstance(result, float) and result.is_integer():
            return f"{expression} = {int(result)}"
        if isinstance(result, float):
            return f"{expression} = {round(result, 8)}"
        return f"{expression} = {result}"
    except Exception as exc:
        return f"Calculation error for '{expression}': {exc}"
