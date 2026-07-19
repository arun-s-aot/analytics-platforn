"""Tests for saved-query parameters.

Key security property: parameter values are BOUND, never interpolated. A value
containing SQL is carried as data in the bind dict, so it can't inject SQL or
widen tenant scope; combined with RLS + the firewall, isolation holds.
"""
import pytest

from app.query.params import (ParamError, build_mongo, build_pg, coerce,
                             find_params)


def test_find_params():
    assert find_params("SELECT * FROM t WHERE a = {{x}} AND b = {{ y }}") == ["x", "y"]


def test_build_pg_produces_named_binds_not_interpolation():
    defs = [{"name": "status", "type": "string"}]
    sql, binds = build_pg("SELECT * FROM submissions WHERE status = {{status}}",
                          defs, {"status": "open"})
    assert sql == "SELECT * FROM submissions WHERE status = %(status)s"
    # The value lives in the bind dict, NOT the SQL text.
    assert binds == {"status": "open"}
    assert "open" not in sql


def test_injection_value_stays_data():
    defs = [{"name": "status", "type": "string"}]
    evil = "x' OR tenant_key <> 'tenant-a"
    sql, binds = build_pg("SELECT * FROM submissions WHERE status = {{status}}",
                          defs, {"status": evil})
    # SQL text is unchanged; the injection attempt is just a bound string value.
    assert sql == "SELECT * FROM submissions WHERE status = %(status)s"
    assert binds["status"] == evil


def test_number_and_date_coercion():
    assert coerce("n", "42", "number") == 42
    assert coerce("n", "3.5", "number") == 3.5
    assert coerce("d", "2026-07-19", "date") == "2026-07-19"


@pytest.mark.parametrize("val,typ", [("abc", "number"), ("2026-13-99", "date")])
def test_bad_values_rejected(val, typ):
    with pytest.raises(ParamError):
        coerce("p", val, typ)


def test_missing_required_param_rejected():
    with pytest.raises(ParamError):
        build_pg("SELECT {{x}}", [{"name": "x", "type": "string"}], {})


def test_default_used_when_value_absent():
    sql, binds = build_pg("SELECT {{x}}", [{"name": "x", "type": "number", "default": 5}], {})
    assert binds == {"x": 5}


def test_undefined_placeholder_rejected():
    with pytest.raises(ParamError):
        build_pg("SELECT {{ghost}}", [], {})


def test_build_mongo_substitutes_typed_values():
    spec = {"collection": "submissions", "op": "find",
            "filter": {"status": "{{status}}", "n": "{{n}}"}}
    out = build_mongo(spec, [{"name": "status", "type": "string"},
                             {"name": "n", "type": "number"}],
                      {"status": "open", "n": "3"})
    assert out["filter"] == {"status": "open", "n": 3}
