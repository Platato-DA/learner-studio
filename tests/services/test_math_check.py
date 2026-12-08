"""Actual isolated computations and typed refusal outside the supported grammar."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from deeptutor.services import math_check
from deeptutor.services.math_check_worker import _guard


@pytest.mark.parametrize(
    "fields,value,scope",
    [
        ({"operation": "simplify", "expression": "2*x + x"}, "3*x", "real_common_domain"),
        (
            {"operation": "differentiate", "expression": "x^3"},
            "3*x**2",
            "where_real_differentiable",
        ),
        (
            {"operation": "differentiate", "expression": "abs(x)"},
            "sign(x)",
            "where_real_differentiable",
        ),
        (
            {"operation": "integrate", "expression": "2*x"},
            "x**2",
            "antiderivative_on_common_domain",
        ),
        ({"operation": "solve", "expression": "x^2 = 4"}, "{-2, 2}", "real_polynomial_solutions"),
        (
            {"operation": "substitute", "expression": "x/y", "substitutions": {"x": "2", "y": "3"}},
            "2/3",
            "real_common_domain",
        ),
        (
            {"operation": "convert", "expression": "36", "from_unit": "km/h", "to_unit": "m/s"},
            "10",
            "unit_conversion",
        ),
        (
            {"operation": "convert", "expression": "32", "from_unit": "°F", "to_unit": "°C"},
            "0",
            "unit_conversion",
        ),
    ],
)
def test_worker_reports_supported_operations_with_scope(fields, value, scope):
    result = math_check.run_math_check(fields)
    assert result.status == "verified", result.reason
    assert result.result == value
    assert result.scope == scope
    assert result.latex
    if fields["operation"] == "convert":
        assert result.unit == fields["to_unit"]


@pytest.mark.parametrize(
    "fields",
    [
        {"operation": "simplify", "expression": "name.attribute"},
        {"operation": "simplify", "expression": "[x for x in (1,2)]"},
        {"operation": "simplify", "expression": "f(u=2)"},
        {"operation": "simplify", "expression": "x**10000000"},
        {"operation": "simplify", "expression": "sqrt(-1)^2"},
        {"operation": "simplify", "expression": "((-1)^0.2)^5"},
        {"operation": "simplify", "expression": "1/0"},
        {"operation": "simplify", "expression": "9999999999999999999999999999999"},
        {"operation": "solve", "expression": "(x-1)/(x-1)=x"},
        {"operation": "solve", "expression": "x^2+1=y"},
        {"operation": "substitute", "expression": "x/x", "substitutions": {"x": "0"}},
        {"operation": "convert", "expression": "2", "from_unit": "m", "to_unit": "h"},
    ],
)
def test_worker_refuses_invalid_or_unproven_requests(fields):
    result = math_check.run_math_check(fields)
    assert result.status == "unverified"
    assert result.reason
    assert result.result is None


def test_numeric_grading_handles_real_units_exactness_and_declared_tolerance():
    assert math_check.grade_numeric_answer("5 m", "500", unit="cm").equivalent is True
    assert math_check.grade_numeric_answer("5千米", "5000", unit="m").equivalent is True
    assert math_check.grade_numeric_answer("(2*pi) rad", "360", unit="°").equivalent is True
    assert math_check.grade_numeric_answer("3/4", "0.75").equivalent is True
    assert (
        math_check.grade_numeric_answer("0.333", "1/3", absolute_tolerance="0.001").equivalent
        is True
    )
    assert (
        math_check.grade_numeric_answer("99", "100", relative_tolerance="0.01").equivalent is True
    )
    assert math_check.grade_numeric_answer("0.333", "1/3").equivalent is False
    mismatch = math_check.grade_numeric_answer("5 s", "5", unit="cm")
    assert (mismatch.status, mismatch.equivalent, mismatch.reason) == (
        "verified",
        False,
        "incompatible_units",
    )
    assert math_check.grade_numeric_answer("5", "5", unit="cm").reason == "unit_required"
    assert math_check.grade_numeric_answer("x", "5").status == "unverified"


@pytest.mark.parametrize("other,equivalent", [("2*x", True), ("2*x+1", False)])
def test_compare_reports_proven_symbolic_equivalence_and_mismatch(other, equivalent):
    result = math_check.run_math_check(
        {"operation": "compare", "expression": "x+x", "other": other}
    )
    assert (result.status, result.equivalent, result.scope) == (
        "verified",
        equivalent,
        "real_common_domain",
    )


@pytest.mark.parametrize(
    "event,args",
    [
        ("socket.connect", ()),
        ("subprocess.Popen", ()),
        ("os.system", ()),
        ("open", ("local", None, os.O_WRONLY)),
    ],
)
def test_worker_rejects_network_processes_and_file_writes(event, args):
    with pytest.raises(PermissionError):
        _guard(event, args)


def test_timeout_settles_the_worker_before_returning(monkeypatch):
    real_popen = math_check.subprocess.Popen
    workers = []

    def record_worker(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        workers.append(process)
        return process

    monkeypatch.setattr(math_check.subprocess, "Popen", record_worker)
    monkeypatch.setattr(math_check, "_WALL_SECONDS", 0.001)
    check = math_check.run_math_check({"operation": "simplify", "expression": "1+2"})
    assert check.status == "unverified"
    assert check.reason == "time_limit"
    assert len(workers) == 1 and workers[0].poll() is not None


def test_resident_memory_watchdog_settles_the_worker(monkeypatch):
    original = math_check.subprocess.Popen
    workers = []

    def record_worker(*args, **kwargs):
        child = original(*args, **kwargs)
        workers.append(child)
        return child

    monkeypatch.setattr(math_check.subprocess, "Popen", record_worker)
    monkeypatch.setattr(
        math_check.psutil,
        "Process",
        lambda _pid: SimpleNamespace(
            memory_info=lambda: SimpleNamespace(rss=math_check._MEMORY_CAP + 1),
        ),
    )
    result = math_check.run_math_check({"operation": "simplify", "expression": "1+2"})
    assert (result.status, result.reason) == ("unverified", "memory_limit")
    assert len(workers) == 1 and workers[0].poll() is not None
