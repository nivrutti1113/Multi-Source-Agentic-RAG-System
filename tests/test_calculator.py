"""Unit tests for the safe AST mathematical calculator tool."""

import math

import pytest

from src.tools.calculator import calculator, safe_evaluate_math


def test_basic_arithmetic_and_precedence():
    assert safe_evaluate_math("(120 + 30) * 2 - 50 / 5") == 290.0
    assert safe_evaluate_math("2 ^ 5") == 32


def test_math_functions_and_constants():
    assert safe_evaluate_math("sqrt(144) + log10(1000)") == 15.0
    assert math.isclose(safe_evaluate_math("sin(pi / 2)"), 1.0, rel_tol=1e-9)


def test_calculator_tool_formatting():
    out = calculator.invoke({"expression": "(412.8 - 306.7) / 306.7 * 100"})
    assert "=" in out
    assert "34.594" in out


@pytest.mark.parametrize(
    "bad_expr",
    [
        "",
        "__import__('os').system('echo hacked')",
        "open('secret.txt').read()",
        "2 ** 5000",
        "unknown_var + 1",
    ],
)
def test_rejects_unsafe_or_invalid_expressions(bad_expr: str):
    with pytest.raises(ValueError):
        safe_evaluate_math(bad_expr)
