"""Single-use math worker. Interpret a bounded expression grammar into SymPy."""

from __future__ import annotations

import ast
from fractions import Fraction
import json
import os
import re
import sys

_MEMORY_CAP = 256 * 1024 * 1024
_MAX_INPUT_BYTES = 8 * 1024
_MAX_EXPRESSION = 192
_NUMERIC_TOKEN = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE]([+-]?\d{1,2}))?", re.ASCII)
_VARIABLE = re.compile(r"[a-zA-Z]", re.ASCII)


class Unverified(ValueError):
    """A safe reason code returned instead of an unsupported conclusion."""


def _limit_process():
    if os.name == "nt":
        import win32api
        import win32job

        job = win32job.CreateJobObject(None, "")
        limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        limits["ProcessMemoryLimit"] = _MEMORY_CAP
        limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
        win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
        return job

    import resource

    # Darwin does not enforce an address-space limit for this process. The
    # parent samples resident memory on every platform and stops the worker.
    limits = [(resource.RLIMIT_CPU, 3)]
    if sys.platform != "darwin":
        limits.append((resource.RLIMIT_AS, _MEMORY_CAP))
    for kind, ceiling in limits:
        _soft, hard = resource.getrlimit(kind)
        cap = ceiling if hard == resource.RLIM_INFINITY else min(hard, ceiling)
        resource.setrlimit(kind, (cap, cap))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    return None


def _guard(event, args):
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.posix_spawn")):
        raise PermissionError("Math checks have no network or process access")
    if event == "os.system":
        raise PermissionError("Math checks cannot run commands")
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        raise PermissionError("Math checks cannot write files")


class ExpressionParser:
    def __init__(self, sympy, *, polynomial=False):
        self.sp = sympy
        self.polynomial = polynomial
        self.symbols = {}
        self.constraints = []
        self.functions = {
            "sqrt": sympy.sqrt,
            "abs": sympy.Abs,
            "sin": sympy.sin,
            "cos": sympy.cos,
            "tan": sympy.tan,
            "exp": sympy.exp,
            "ln": sympy.log,
            "log": sympy.log,
        }

    def variable(self, name):
        if not _VARIABLE.fullmatch(name) or name in {"e", "E"}:
            raise Unverified("invalid_variable")
        if name not in self.symbols:
            if len(self.symbols) >= 6:
                raise Unverified("expression_too_large")
            self.symbols[name] = self.sp.Symbol(name, real=True)
        return self.symbols[name]

    def parse(self, text):
        if not isinstance(text, str) or not 1 <= len(text) <= _MAX_EXPRESSION:
            raise Unverified("invalid_expression")
        text = text.strip().replace("^", "**")
        try:
            expression = ast.parse(text, mode="eval")
        except (SyntaxError, ValueError) as exc:
            raise Unverified("invalid_expression") from exc
        if sum(1 for _ in ast.walk(expression)) > 96:
            raise Unverified("expression_too_large")
        value = self._part(expression.body, text, depth=0)
        self.check_domain()
        return value

    def check_domain(self, substitutions=None):
        for kind, argument in self.constraints:
            if substitutions:
                argument = argument.subs(substitutions, simultaneous=True)
            value = self.sp.simplify(argument)
            possible = {
                "nonnegative": value.is_nonnegative,
                "positive": value.is_positive,
                "nonzero": False
                if value.is_zero is True
                else True
                if value.is_zero is False
                else None,
            }[kind]
            if (
                value.is_real is False
                or value.is_finite is False
                or possible is False
                or (not value.free_symbols and possible is not True)
            ):
                raise Unverified("outside_real_domain")

    def _literal(self, node, text):
        word = ast.get_source_segment(text, node) or ""
        match = _NUMERIC_TOKEN.fullmatch(word)
        if match is None:
            raise Unverified("invalid_number")
        if sum(character.isdigit() for character in word) > 24 or abs(int(match[1] or 0)) > 24:
            raise Unverified("number_too_large")
        return self.sp.Rational(word)

    def _exponent(self, node, text):
        if isinstance(node, ast.Constant):
            return self._literal(node, text)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            if isinstance(node.operand, ast.Constant):
                value = self._literal(node.operand, text)
                return -value if isinstance(node.op, ast.USub) else value
        raise Unverified("unsupported_exponent")

    def _part(self, node, text, *, depth):
        if depth > 14:
            raise Unverified("expression_too_large")
        sp = self.sp
        if isinstance(node, ast.Constant):
            return self._literal(node, text)
        if isinstance(node, ast.Name):
            if node.id == "pi":
                return sp.pi
            if node.id in {"e", "E"}:
                return sp.E
            return self.variable(node.id)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = self._part(node.operand, text, depth=depth + 1)
            return sp.Mul(-1, value, evaluate=False) if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp):
            left = self._part(node.left, text, depth=depth + 1)
            if isinstance(node.op, ast.Pow):
                exponent = self._exponent(node.right, text)
                if abs(exponent) > 12 or exponent.q > 16:
                    raise Unverified("unsupported_exponent")
                if (
                    self.polynomial
                    and left.free_symbols
                    and (not exponent.is_Integer or exponent < 0)
                ):
                    raise Unverified("non_polynomial_equation")
                if exponent < 0:
                    self.constraints.append(("nonzero", left))
                # Fractional powers use SymPy's principal branch. Only accept
                # it on the part of the real domain where the base is nonnegative.
                if not exponent.is_Integer:
                    self.constraints.append(("nonnegative", left))
                return sp.Pow(left, exponent, evaluate=False)
            right = self._part(node.right, text, depth=depth + 1)
            if isinstance(node.op, ast.Add):
                return sp.Add(left, right, evaluate=False)
            if isinstance(node.op, ast.Sub):
                return sp.Add(left, sp.Mul(-1, right, evaluate=False), evaluate=False)
            if isinstance(node.op, ast.Mult):
                return sp.Mul(left, right, evaluate=False)
            if isinstance(node.op, ast.Div):
                if self.polynomial and (
                    right.free_symbols or sp.simplify(right).is_zero is not False
                ):
                    raise Unverified("non_polynomial_equation")
                self.constraints.append(("nonzero", right))
                return sp.Mul(left, sp.Pow(right, -1, evaluate=False), evaluate=False)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in self.functions
            and len(node.args) == 1
            and not node.keywords
        ):
            argument = self._part(node.args[0], text, depth=depth + 1)
            if self.polynomial and argument.free_symbols:
                raise Unverified("non_polynomial_equation")
            if node.func.id == "sqrt":
                self.constraints.append(("nonnegative", argument))
            elif node.func.id in {"ln", "log"}:
                self.constraints.append(("positive", argument))
            elif node.func.id == "tan":
                self.constraints.append(("nonzero", sp.cos(argument)))
            return self.functions[node.func.id](argument, evaluate=False)
        raise Unverified("invalid_expression")


# Unit dimensions are (length, mass, time). Scales are exact SI fractions.
_UNITS = {
    "1": ((0, 0, 0), "1"),
    "m": ((1, 0, 0), "1"),
    "cm": ((1, 0, 0), "1/100"),
    "mm": ((1, 0, 0), "1/1000"),
    "um": ((1, 0, 0), "1/1000000"),
    "km": ((1, 0, 0), "1000"),
    "in": ((1, 0, 0), "127/5000"),
    "ft": ((1, 0, 0), "381/1250"),
    "kg": ((0, 1, 0), "1"),
    "g": ((0, 1, 0), "1/1000"),
    "mg": ((0, 1, 0), "1/1000000"),
    "lb": ((0, 1, 0), "0.45359237"),
    "s": ((0, 0, 1), "1"),
    "ms": ((0, 0, 1), "1/1000"),
    "min": ((0, 0, 1), "60"),
    "h": ((0, 0, 1), "3600"),
    "L": ((3, 0, 0), "1/1000"),
    "mL": ((3, 0, 0), "1/1000000"),
    "Hz": ((0, 0, -1), "1"),
    "N": ((1, 1, -2), "1"),
    "J": ((2, 1, -2), "1"),
    "kJ": ((2, 1, -2), "1000"),
    "Pa": ((-1, 1, -2), "1"),
    "kPa": ((-1, 1, -2), "1000"),
    "W": ((2, 1, -3), "1"),
}
_TEMPERATURES = {"K": ("1", "0"), "degC": ("1", "273.15"), "degF": ("5/9", "45967/180")}
_UNIT_PART = re.compile(r"([A-Za-z]+|1)(?:\^(-?[1-3]))?", re.ASCII)


def _unit(text):
    text = text.replace("°", "deg").replace("µ", "u").replace("μ", "u").replace("·", "*")
    text = text.replace("²", "^2").replace("³", "^3").replace(" ", "")
    if text in _TEMPERATURES:
        scale, offset = map(Fraction, _TEMPERATURES[text])
        return "temperature", scale, offset
    if text in {"deg", "rad"}:
        return "angle", text, Fraction(0)

    parts = re.split(r"([*/])", text)
    if len(parts) > 9:
        raise Unverified("unknown_unit")
    dimensions = (0, 0, 0)
    scale = Fraction(1)
    for index in range(0, len(parts), 2):
        match = _UNIT_PART.fullmatch(parts[index])
        if match is None or match[1] not in _UNITS:
            raise Unverified("unknown_unit")
        exponent = int(match[2] or 1) * (-1 if index > 0 and parts[index - 1] == "/" else 1)
        kinds, factor = _UNITS[match[1]]
        dimensions = tuple(left + right * exponent for left, right in zip(dimensions, kinds))
        scale *= Fraction(factor) ** exponent
    return dimensions, scale, Fraction(0)


def _convert(sp, value, source, target):
    from_kind, from_scale, from_offset = _unit(source)
    to_kind, to_scale, to_offset = _unit(target)
    if from_kind != to_kind:
        raise Unverified("incompatible_units")
    if value.free_symbols or value.is_real is not True or value.is_finite is not True:
        raise Unverified("numeric_value_required")
    if from_kind == "angle":
        from_scale = sp.pi / 180 if from_scale == "deg" else 1
        to_scale = sp.pi / 180 if to_scale == "deg" else 1
        return value * from_scale / to_scale
    return (value * sp.Rational(from_scale) + sp.Rational(from_offset - to_offset)) / sp.Rational(
        to_scale
    )


def _result(sp, value, *, scope=None, equivalent=None, reason=None):
    if value.has(sp.nan, sp.zoo, sp.oo, -sp.oo, sp.I, sp.Integral, sp.Derivative, sp.ConditionSet):
        raise Unverified("undetermined_result")
    if getattr(value, "is_real", None) is False:
        raise Unverified("non_real_result")
    text = sp.sstr(value)
    latex = sp.latex(value)
    if len(text) > 3000 or len(latex) > 3000:
        raise Unverified("result_too_large")
    return {
        "status": "verified",
        "result": text,
        "latex": latex,
        "scope": scope,
        "equivalent": equivalent,
        "reason": reason,
    }


def _check(payload):
    import sympy as sp

    op = payload["operation"]
    parser = ExpressionParser(sp, polynomial=op == "solve")
    original = payload["expression"]
    scope = "real_common_domain"
    if op == "solve":
        variable = parser.variable(payload.get("variable", "x"))
        left, separator, right = original.partition("=")
        expression = parser.parse(left) - (parser.parse(right) if separator else 0)
        if expression.free_symbols - {variable} or expression.is_polynomial(variable) is not True:
            raise Unverified("non_polynomial_equation")
        polynomial = sp.Poly(expression, variable)
        if polynomial.degree() > 8:
            raise Unverified("unsupported_polynomial_degree")
        solutions = sp.solveset(expression, variable, domain=sp.S.Reals)
        if not isinstance(solutions, sp.FiniteSet) and solutions != sp.S.EmptySet:
            raise Unverified("undetermined_solution_set")
        if any(
            sp.simplify(expression.subs(variable, root)).is_zero is not True for root in solutions
        ):
            raise Unverified("undetermined_solution_set")
        return _result(sp, solutions, scope="real_polynomial_solutions")

    expression = parser.parse(original)
    if op == "simplify":
        value = sp.simplify(expression)
    elif op == "differentiate":
        value = sp.diff(expression, parser.variable(payload.get("variable", "x")))
        scope = "where_real_differentiable"
    elif op == "integrate":
        variable = parser.variable(payload.get("variable", "x"))
        value = sp.integrate(expression, variable)
        if (
            value.has(sp.Integral)
            or sp.simplify(sp.diff(value, variable) - expression).is_zero is not True
        ):
            raise Unverified("undetermined_antiderivative")
        scope = "antiderivative_on_common_domain"
    elif op == "substitute":
        substitutions = {}
        for name, replacement in payload.get("substitutions", {}).items():
            variable = parser.variable(name)
            value = sp.simplify(parser.parse(replacement))
            if (
                variable not in expression.free_symbols
                or value.free_symbols
                or value.is_real is not True
            ):
                raise Unverified("invalid_substitution")
            substitutions[variable] = value
        if not substitutions:
            raise Unverified("invalid_substitution")
        parser.check_domain(substitutions)
        value = sp.simplify(expression.subs(substitutions, simultaneous=True))
    elif op == "convert":
        value = _convert(sp, sp.simplify(expression), payload["from_unit"], payload["to_unit"])
        return {**_result(sp, value, scope="unit_conversion"), "unit": payload["to_unit"]}
    elif op == "compare":
        other = parser.parse(payload["other"])
        if payload.get("from_unit") and payload.get("to_unit"):
            try:
                expression = _convert(
                    sp, sp.simplify(expression), payload["from_unit"], payload["to_unit"]
                )
            except Unverified as exc:
                if str(exc) == "incompatible_units":
                    return _result(
                        sp, sp.false, scope="numeric_comparison", equivalent=False, reason=str(exc)
                    )
                raise
        numeric = not (expression.free_symbols or other.free_symbols)
        if payload.get("numeric_only") and not numeric:
            raise Unverified("numeric_value_required")
        delta = sp.simplify(expression - other)
        if numeric:
            expected = sp.simplify(other)
            if (
                delta.is_real is not True
                or delta.is_finite is not True
                or expected.is_real is not True
                or expected.is_finite is not True
            ):
                raise Unverified("undetermined_result")
            tolerances = [
                sp.simplify(parser.parse(payload.get(key) or "0"))
                for key in ("absolute_tolerance", "relative_tolerance")
            ]
            if any(
                t.free_symbols or t.is_nonnegative is not True or t.is_finite is not True
                for t in tolerances
            ):
                raise Unverified("invalid_tolerance")
            bound = sp.Max(tolerances[0], sp.Abs(expected) * tolerances[1])
            comparison = sp.Le(sp.Abs(delta), bound)
            scope = "numeric_comparison"
        else:
            comparison = (
                sp.true if delta.is_zero is True else sp.false if delta.is_zero is False else None
            )
        if comparison not in (sp.true, sp.false):
            raise Unverified("undetermined_comparison")
        return _result(sp, comparison, scope=scope, equivalent=comparison == sp.true)
    else:
        raise Unverified("unsupported_operation")
    return _result(sp, value, scope=scope)


def main():
    try:
        job = _limit_process()
    except (ImportError, OSError, RuntimeError, ValueError):
        print('{"status":"unverified","reason":"worker_limits_unavailable"}')
        return
    sys.addaudithook(_guard)
    try:
        data = sys.stdin.buffer.read(_MAX_INPUT_BYTES + 1)
        if len(data) > _MAX_INPUT_BYTES:
            raise Unverified("input_too_large")
        report = _check(json.loads(data))
    except Unverified as exc:
        report = {"status": "unverified", "reason": str(exc)}
    except ImportError:
        report = {"status": "unverified", "reason": "engine_unavailable"}
    except Exception:  # Worker never sends raw exceptions or local paths back.
        report = {"status": "unverified", "reason": "undetermined_result"}
    print(json.dumps(report, ensure_ascii=False), flush=True)
    del job


if __name__ == "__main__":
    main()
