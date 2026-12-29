#!/usr/bin/env python3
"""eq_dimension.py - deterministic unit parsing and dimensional consistency.

Dimension vectors are 7-tuples of Fractions ordered as policy["dimensions"]
(M, L, T, I, K, N, J).  Unknown dimensions produce 'skipped' verdicts, never
failed checks and never refusals.
"""
from __future__ import annotations

import re
import sys
from fractions import Fraction

sys.dont_write_bytecode = True

import eqcore as E


def zero_dim(policy):
    return tuple(Fraction(0) for _ in policy["dimensions"])


def vec_from_list(lst):
    return tuple(Fraction(x) for x in lst)


def dim_to_str(dim, policy=None):
    if dim is None:
        return None
    names = (policy or {"dimensions": ["M", "L", "T", "I", "K", "N", "J"]})["dimensions"]
    parts = []
    for name, val in zip(names, dim):
        if val == 0:
            continue
        if val.denominator == 1:
            parts.append("%s^%d" % (name, val.numerator))
        else:
            parts.append("%s^(%d/%d)" % (name, val.numerator, val.denominator))
    return " ".join(parts) if parts else "dimensionless"


def dim_mul(a, b):
    if a is None or b is None:
        return None
    return tuple(x + y for x, y in zip(a, b))


def dim_div(a, b):
    if a is None or b is None:
        return None
    return tuple(x - y for x, y in zip(a, b))


def dim_scale(a, factor):
    if a is None:
        return None
    f = Fraction(factor).limit_denominator(1000) if not isinstance(factor, Fraction) else factor
    return tuple(x * f for x in a)


class _UnitParser:
    def __init__(self, text, policy):
        self.text = text
        self.policy = policy
        self.i = 0
        self.toks = self._tokenize(text)
        self.unsupported = None

    def _tokenize(self, s):
        toks = []
        i = 0
        n = len(s)
        while i < n:
            c = s[i]
            if c.isspace():
                i += 1
                continue
            if c in "*\u00b7\u22c5.":
                toks.append(("mul", c))
                i += 1
                continue
            if c == "/":
                toks.append(("div", c))
                i += 1
                continue
            if c == "^":
                toks.append(("pow", c))
                i += 1
                continue
            if c == "(":
                toks.append(("lp", c))
                i += 1
                continue
            if c == ")":
                toks.append(("rp", c))
                i += 1
                continue
            if c in "+-":
                toks.append(("sign", c))
                i += 1
                continue
            if c.isdigit():
                m = re.match(r"\d+", s[i:])
                toks.append(("num", m.group(0)))
                i += len(m.group(0))
                continue
            m = re.match(r"[A-Za-z\u00b5\u03bc\u03a9\u00c5\u00b0%_]+", s[i:])
            if m:
                toks.append(("name", m.group(0)))
                i += len(m.group(0))
                continue
            toks.append(("unknown", c))
            i += 1
        return toks

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def next(self):
        t = self.peek()
        if t is not None:
            self.i += 1
        return t

    def parse(self):
        if not self.toks:
            return {"error": "empty_unit"}
        try:
            dim, scale = self._expr()
            if self.peek() is not None:
                return {"error": "trailing_unit_tokens"}
            if self.unsupported:
                return {"error": "affine_unit_unsupported:" + self.unsupported}
            return {"dim": dim, "scale": scale, "unit": self.text.strip()}
        except Exception as exc:
            return {"error": "unit_parse_error:%s" % exc}

    def _expr(self):
        dim, scale = self._term()
        while True:
            t = self.peek()
            if t and t[0] == "div":
                self.next()
                d2, s2 = self._term()
                dim = dim_div(dim, d2)
                if s2 == 0:
                    raise ValueError("zero_unit_scale")
                scale = scale / s2
            else:
                break
        return dim, scale

    def _term(self):
        dim, scale = self._factor()
        while True:
            t = self.peek()
            if t is None:
                break
            if t[0] == "mul":
                self.next()
                d2, s2 = self._factor()
                dim = dim_mul(dim, d2)
                scale = scale * s2
            elif t[0] in ("name", "lp"):
                d2, s2 = self._factor()
                dim = dim_mul(dim, d2)
                scale = scale * s2
            else:
                break
        return dim, scale

    def _factor(self):
        t = self.peek()
        if t is None:
            raise ValueError("missing_unit_factor")
        if t[0] == "lp":
            self.next()
            dim, scale = self._expr()
            if not (self.peek() and self.peek()[0] == "rp"):
                raise ValueError("unclosed_unit_paren")
            self.next()
        elif t[0] == "name":
            self.next()
            name = t[1]
            # Greek mu (U+03BC) and micro sign (U+00B5) are visually identical
            # SI prefixes; normalise to the micro-sign spelling in the policy.
            if "\u03bc" in name:
                name = name.replace("\u03bc", "\u00b5")
            units = self.policy.get("units", {})
            affine = self.policy.get("affine_units", {})
            if name in affine:
                self.unsupported = name
                a = affine[name]
                dim = vec_from_list(a["dim"])
                scale = 1.0
            elif name in units:
                u = units[name]
                dim = vec_from_list(u["dim"])
                scale = float(u.get("scale", 1.0))
            elif name == "dimensionless":
                dim = zero_dim(self.policy)
                scale = 1.0
            else:
                raise ValueError("unknown_unit:" + name)
        elif t[0] == "num" and t[1] == "1":
            self.next()
            dim = zero_dim(self.policy)
            scale = 1.0
        else:
            raise ValueError("unexpected_unit_token:%s" % (t,))
        # optional exponent
        t2 = self.peek()
        if t2 and t2[0] == "pow":
            self.next()
            exp = self._exponent()
            dim = dim_scale(dim, exp)
            try:
                scale = scale ** float(exp)
            except Exception:
                pass
        return dim, scale

    def _exponent(self):
        sign = 1
        t = self.peek()
        if t and t[0] == "sign":
            self.next()
            sign = -1 if t[1] == "-" else 1
        t = self.peek()
        if t is None:
            raise ValueError("missing_exponent")
        if t[0] == "lp":
            self.next()
            frac = self._exponent_core(sign)
            if not (self.peek() and self.peek()[0] == "rp"):
                raise ValueError("unclosed_exponent_paren")
            self.next()
            return frac
        return self._exponent_core(sign)

    def _exponent_core(self, sign):
        t = self.peek()
        if t is None or t[0] != "num":
            raise ValueError("bad_exponent")
        self.next()
        n = int(t[1])
        t2 = self.peek()
        # fractional exponent only when '/' is immediately followed by a number
        if t2 and t2[0] == "div":
            nxt = self.toks[self.i + 1] if self.i + 1 < len(self.toks) else None
            if nxt and nxt[0] == "num":
                self.next()  # consume '/'
                self.next()  # consume denominator number
                if int(nxt[1]) == 0:
                    raise ValueError("zero_exponent_denominator")
                return Fraction(sign * n, int(nxt[1]))
        return Fraction(sign * n)


def parse_unit_expr(unit_text, policy):
    """Parse a unit expression into {dim, scale, unit} or {error}."""
    if unit_text is None:
        return {"error": "missing_unit"}
    if isinstance(unit_text, (list, tuple)):
        try:
            return {"dim": vec_from_list(unit_text), "scale": 1.0, "unit": "declared_vector"}
        except Exception as exc:
            return {"error": "bad_dimension_vector:%s" % exc}
    s = str(unit_text).strip()
    if not s:
        return {"error": "empty_unit"}
    if s in ("1", "dimensionless", "none", "None"):
        return {"dim": zero_dim(policy), "scale": 1.0, "unit": "1"}
    return _UnitParser(s, policy).parse()


def parse_dimension_str(dim_text, policy):
    """Parse a dimension string such as 'L T^-1' or 'M L^2 T^-2'."""
    if dim_text is None:
        return None
    if isinstance(dim_text, (list, tuple)):
        try:
            if len(dim_text) == len(policy["dimensions"]):
                return vec_from_list(dim_text)
        except Exception:
            return None
    if isinstance(dim_text, dict):
        out = []
        for name in policy["dimensions"]:
            out.append(Fraction(str(dim_text.get(name, 0))))
        return tuple(out)
    s = str(dim_text).strip()
    if not s or s in ("dimensionless", "none", "None", "1"):
        return zero_dim(policy)
    names = policy["dimensions"]
    vals = {n: Fraction(0) for n in names}
    # strip separators and allow ^ exponents
    s = s.replace("*", " ").replace("\u00b7", " ").replace(".", " ")
    tokens = re.findall(r"[A-Za-z]+|\^|[+-]?\d+(?:/\d+)?|\(|\)", s)
    i = 0
    ok = False
    while i < len(tokens):
        tok = tokens[i]
        if tok in names:
            name = tok
            i += 1
            exp = Fraction(1)
            if i < len(tokens) and tokens[i] == "^":
                i += 1
                if i < len(tokens):
                    try:
                        exp = Fraction(tokens[i])
                    except Exception:
                        return None
                    i += 1
            vals[name] += exp
            ok = True
        elif tok in ("+", "-"):
            i += 1
        else:
            return None
    if not ok and s:
        return None
    return tuple(vals[n] for n in names)


def unit_dimension_matches(unit_text, dim_text, policy):
    """Compare a declared unit against a declared dimension.

    Returns dict {verdict, offending_value, limit, unit_dim, declared_dim}
    """
    u = parse_unit_expr(unit_text, policy)
    d = parse_dimension_str(dim_text, policy)
    out = {
        "field": "symbol.unit_dimension", "verdict": "skipped",
        "offending_value": None, "limit": policy["rules"]["Y08"]["limit"],
        "unit_dim": None, "declared_dim": None,
    }
    if "error" in u:
        out["reason"] = u["error"]
        return out, None
    out["unit_dim"] = dim_to_str(u["dim"], policy)
    if d is None:
        out["reason"] = "dimension_not_declared_or_unparsable"
        return out, u["dim"]
    out["declared_dim"] = dim_to_str(d, policy)
    if u["dim"] == d:
        out["verdict"] = "pass"
    else:
        out["verdict"] = "fail"
        out["offending_value"] = out["unit_dim"]
        out["limit"] = out["declared_dim"]
    return out, u["dim"]


def _apply_scripts_dim(base_dim, node, sym_dims, policy, findings, eq_field):
    """Handle superscript/subscript for dimension inference."""
    t = node.get("type")
    if t == "superscript":
        base = node.get("base")
        bd = infer_expr_dim(base, sym_dims, policy, findings, eq_field)
        exp = node.get("sup")
        exp_dim = infer_expr_dim(exp, sym_dims, policy, findings, eq_field)
        if exp_dim is not None and exp_dim != zero_dim(policy):
            findings.append(E.make_finding(
                policy, "D03", eq_field + ".exponent", dim_to_str(exp_dim, policy),
                "exponent must be dimensionless", limit="dimensionless"))
            return None
        try:
            exp_val = E.evaluate_ast(exp, {}, policy)
        except Exception:
            return None
        try:
            fac = Fraction(exp_val).limit_denominator(1000)
        except Exception:
            return None
        return dim_scale(bd, fac)
    if t == "subscript":
        base = node.get("base")
        sub = node.get("sub")
        nm = None
        if isinstance(base, dict) and base.get("type") == "identifier" and isinstance(sub, dict) and sub.get("type") == "identifier":
            nm = str(base.get("name")) + "_" + str(sub.get("name"))
        if nm and nm in sym_dims:
            return sym_dims.get(nm)
        return infer_expr_dim(base, sym_dims, policy, findings, eq_field)
    if t == "subsup":
        base = node.get("base")
        sub = node.get("sub")
        exp = node.get("sup")
        nm = None
        if isinstance(base, dict) and base.get("type") == "identifier" and isinstance(sub, dict) and sub.get("type") == "identifier":
            nm = str(base.get("name")) + "_" + str(sub.get("name"))
        bd = sym_dims.get(nm) if (nm and nm in sym_dims) else infer_expr_dim(base, sym_dims, policy, findings, eq_field)
        exp_dim = infer_expr_dim(exp, sym_dims, policy, findings, eq_field)
        if exp_dim is not None and exp_dim != zero_dim(policy):
            findings.append(E.make_finding(
                policy, "D03", eq_field + ".exponent", dim_to_str(exp_dim, policy),
                "exponent must be dimensionless", limit="dimensionless"))
            return None
        try:
            exp_val = E.evaluate_ast(exp, {}, policy)
            fac = Fraction(exp_val).limit_denominator(1000)
        except Exception:
            return None
        return dim_scale(bd, fac)
    return infer_expr_dim(node, sym_dims, policy, findings, eq_field)


def infer_expr_dim(ast, sym_dims, policy, findings, eq_field):
    """Infer dimension of an expression AST; returns tuple or None (unknown)."""
    if not isinstance(ast, dict):
        return None
    t = ast.get("type")
    z = zero_dim(policy)
    if t == "number":
        return z
    if t == "identifier":
        name = ast.get("name")
        if name in sym_dims:
            return sym_dims.get(name)
        return None
    if t == "accent":
        return infer_expr_dim(ast.get("base"), sym_dims, policy, findings, eq_field)
    if t in ("superscript", "subscript", "subsup"):
        return _apply_scripts_dim(None, ast, sym_dims, policy, findings, eq_field)
    if t == "fraction":
        a = infer_expr_dim(ast.get("num"), sym_dims, policy, findings, eq_field)
        b = infer_expr_dim(ast.get("den"), sym_dims, policy, findings, eq_field)
        return dim_div(a, b)
    if t == "sqrt":
        rad = infer_expr_dim(ast.get("radicand"), sym_dims, policy, findings, eq_field)
        n = Fraction(2)
        if ast.get("index") is not None:
            idim = infer_expr_dim(ast.get("index"), sym_dims, policy, findings, eq_field)
            if idim is not None and idim != z:
                findings.append(E.make_finding(policy, "D03", eq_field + ".root_index",
                                               dim_to_str(idim, policy),
                                               "root index must be dimensionless", limit="dimensionless"))
                return None
            try:
                n = Fraction(E.evaluate_ast(ast.get("index"), {}, policy)).limit_denominator(100)
                if n == 0:
                    return None
            except Exception:
                return None
        return dim_scale(rad, Fraction(1, 1) / n)
    if t == "function":
        return _function_dim(ast, sym_dims, policy, findings, eq_field)
    if t == "fenced":
        return _seq_dim(ast.get("children", []), sym_dims, policy, findings, eq_field)
    if t == "row":
        return _seq_dim(ast.get("children", []), sym_dims, policy, findings, eq_field)
    if t == "text" or t == "unknown":
        return None
    if t == "table":
        return None
    return None


def _function_dim(ast, sym_dims, policy, findings, eq_field):
    name = ast.get("name")
    spec = policy.get("functions", {}).get(name)
    arg = ast.get("arg")
    ad = infer_expr_dim(arg, sym_dims, policy, findings, eq_field) if arg is not None else None
    z = zero_dim(policy)
    if spec is None:
        # unknown function: be permissive only if arg dim known and dimensionless
        return None
    arg_rule = spec.get("arg", "any")
    res_rule = spec.get("result", "dimensionless")
    if arg_rule == "dimensionless":
        if ad is not None and ad != z:
            findings.append(E.make_finding(
                policy, "D04", eq_field + ".function." + str(name),
                dim_to_str(ad, policy),
                "transcendental function argument must be dimensionless", limit="dimensionless"))
            return None
        base = z
    else:
        base = ad
    if res_rule == "dimensionless":
        out = z
    elif res_rule == "same_as_arg":
        out = ad
    elif res_rule == "half_power":
        out = dim_scale(ad, Fraction(1, 2))
    elif res_rule == "same_as_args":
        out = ad
    else:
        out = None
    scr = ast.get("script")
    if isinstance(scr, dict) and scr.get("sup") is not None:
        ed = infer_expr_dim(scr.get("sup"), sym_dims, policy, findings, eq_field)
        if ed is not None and ed != z:
            findings.append(E.make_finding(policy, "D03", eq_field + ".function_exponent",
                                           dim_to_str(ed, policy),
                                           "exponent must be dimensionless", limit="dimensionless"))
            return None
        try:
            fac = Fraction(E.evaluate_ast(scr.get("sup"), {}, policy)).limit_denominator(1000)
            out = dim_scale(out, fac)
        except Exception:
            return None
    return out


def _seq_dim(children, sym_dims, policy, findings, eq_field):
    if not children:
        return None
    tokens = []
    for c in children:
        if isinstance(c, dict) and c.get("type") == "operator":
            tokens.append(("op", E.norm_operator(c.get("value", ""))))
        else:
            tokens.append(("atom", c))
    pos = [0]
    state = {"reported_additive": 0}

    def peek():
        return tokens[pos[0]] if pos[0] < len(tokens) else None

    def parse_expr():
        val = parse_term()
        while True:
            tk = peek()
            if tk and tk[0] == "op" and tk[1] in ("+", "-"):
                pos[0] += 1
                rhs = parse_term()
                val = add_dims(val, rhs, tk[1])
            else:
                break
        return val

    def add_dims(a, b, op):
        if a is None or b is None:
            return None
        if a == b:
            return a
        state["reported_additive"] += 1
        findings.append(E.make_finding(
            policy, "D01", eq_field + ".additive",
            dim_to_str(b, policy),
            "additive operands have different dimensions (lhs %s vs rhs %s)" % (dim_to_str(a, policy), dim_to_str(b, policy)),
            limit=dim_to_str(a, policy)))
        return None

    def parse_term():
        val = parse_unary()
        while True:
            tk = peek()
            if tk is None:
                break
            if tk[0] == "op" and tk[1] in ("*", "/"):
                pos[0] += 1
                rhs = parse_unary()
                val = dim_mul(val, rhs) if tk[1] == "*" else dim_div(val, rhs)
            elif tk[0] == "atom":
                rhs = parse_unary()
                val = dim_mul(val, rhs)
            else:
                break
        return val

    def parse_unary():
        tk = peek()
        if tk is None:
            return None
        if tk[0] == "op" and tk[1] in ("+", "-"):
            pos[0] += 1
            return parse_unary()
        if tk[0] == "op":
            return None
        pos[0] += 1
        return infer_expr_dim(tk[1], sym_dims, policy, findings, eq_field)

    out = parse_expr()
    if pos[0] != len(tokens):
        return None
    return out


def check_equation_dimension(record, sym_dims, policy):
    """Dimension check for one parsed equation record. Never raises."""
    eq_id = record.get("equation_id", "eq")
    ast = record.get("ast")
    out = {
        "equation_id": eq_id, "category": "dimension", "field": eq_id + ".dimension",
        "verdict": "skipped", "offending_value": None,
        "limit": "same_dimension_on_both_sides_of_equality",
        "lhs_dimension": None, "rhs_dimension": None,
        "relation": None, "findings": [],
    }
    try:
        if ast is None:
            out["reason"] = "no_ast"
            return out
        if ast.get("type") == "table":
            rows_out = []
            any_fail = False
            any_pass = False
            for ri, row in enumerate(ast.get("rows", [])):
                items = []
                for cell in row:
                    if isinstance(cell, dict) and cell.get("type") == "row":
                        items.extend(cell.get("children", []))
                    elif isinstance(cell, dict):
                        items.append(cell)
                row_ast = E.n_row(items)
                sub = {"equation_id": "%s.r%d" % (eq_id, ri), "ast": row_ast}
                r = check_equation_dimension(sub, sym_dims, policy)
                rows_out.append(r)
                any_fail = any_fail or r["verdict"] == "fail"
                any_pass = any_pass or r["verdict"] == "pass"
                out["findings"].extend(r.get("findings", []))
            out["verdict"] = "fail" if any_fail else ("pass" if any_pass else "skipped")
            out["table_checks"] = rows_out
            return out
        rel = E.split_relation(ast, policy)
        if rel is not None:
            lhs, op, rhs = rel
            out["relation"] = op
            ld = infer_expr_dim(lhs, sym_dims, policy, out["findings"], out["field"] + ".lhs")
            rd = infer_expr_dim(rhs, sym_dims, policy, out["findings"], out["field"] + ".rhs")
            out["lhs_dimension"] = dim_to_str(ld, policy)
            out["rhs_dimension"] = dim_to_str(rd, policy)
            if ld is None or rd is None:
                hard = [f for f in out["findings"] if f.get("rule_id") in ("D01", "D03", "D04")]
                if hard:
                    out["verdict"] = "fail"
                    out["offending_value"] = hard[0].get("offending_value")
                    out["limit"] = hard[0].get("limit")
                else:
                    out["verdict"] = "skipped"
                    out["reason"] = "unknown_symbol_dimension"
                    out["offending_value"] = None
                    out["limit"] = "known_dimension_for_every_symbol"
                    out["findings"].append(E.make_finding(
                        policy, "D05", out["field"], "unknown_dimension",
                        "dimension check skipped because at least one symbol dimension is unknown",
                        limit="known_dimension_for_every_symbol"))
                return out
            if ld == rd:
                out["verdict"] = "pass"
                out["offending_value"] = None
                out["limit"] = dim_to_str(ld, policy)
            else:
                out["verdict"] = "fail"
                out["offending_value"] = out["rhs_dimension"]
                out["limit"] = out["lhs_dimension"]
                rule = "D06" if op in ("<", ">", "\u2264", "\u2265") else "D02"
                out["findings"].append(E.make_finding(
                    policy, rule, out["field"], out["rhs_dimension"],
                    "left side %s vs right side %s" % (out["lhs_dimension"], out["rhs_dimension"]),
                    limit=out["lhs_dimension"]))
            return out
        d = infer_expr_dim(ast, sym_dims, policy, out["findings"], out["field"])
        if out["findings"]:
            out["verdict"] = "fail"
            first = out["findings"][0]
            out["offending_value"] = first.get("offending_value")
            out["limit"] = first.get("limit")
        elif d is None:
            out["verdict"] = "skipped"
            out["limit"] = "known_dimension_for_every_symbol"
            out["reason"] = "unknown_symbol_dimension_or_not_an_expression"
        else:
            out["verdict"] = "pass"
            out["lhs_dimension"] = dim_to_str(d, policy)
            out["offending_value"] = None
            out["limit"] = dim_to_str(d, policy)
        return out
    except Exception as exc:
        out["verdict"] = "skipped"
        out["reason"] = "dimension_check_exception:%s" % exc
        return out
