from copy import deepcopy
import pytest
from hongqian.semantics import int32, parse_int, run_trace, Unsupported, BehaviorError
from hongqian.codegen import render_page, generate_project


def model(expression=None):
    return {"schema_version": "0.1", "source": {"sha256": "a" * 64}, "status": "supported",
            "ui": {"type": "column", "id": "root", "children": [{"type": "text", "id": "result", "text": "0"}, {"type": "button", "id": "go", "text": "Go", "on_click": "go"}]},
            "state": [], "on_start": [], "handlers": [{"name": "go", "operations": [{"op": "set_text", "target": "result", "expr": {"kind": "to_string", "expr": expression or {"kind": "literal", "value": 0}}}]}], "diagnostics": []}


@pytest.mark.parametrize("a,op,b,expected", [(2147483647, "+", 1, "-2147483648"), (-2147483648, "/", -1, "-2147483648"), (-7, "/", 3, "-2"), (-7, "%", 3, "-1"), (65536, "*", 65536, "0")])
def test_java_int32_contract(a, op, b, expected):
    ir = model({"kind": "binary", "operator": op, "left": {"kind": "literal", "value": a}, "right": {"kind": "literal", "value": b}})
    assert run_trace(ir, [{"click": "go"}])["snapshots"][-1]["text"]["result"] == expected


@pytest.mark.parametrize("value", ["", " 1", "1 ", "1.0", "0x10", "2147483648", "-2147483649", "１２"])
def test_parse_int_does_not_silently_use_js_number_semantics(value):
    with pytest.raises(BehaviorError): parse_int(value)


def test_zero_division_is_an_error():
    ir = model({"kind": "binary", "operator": "/", "left": {"kind": "literal", "value": 1}, "right": {"kind": "literal", "value": 0}})
    with pytest.raises(BehaviorError): run_trace(ir, [{"click": "go"}])


@pytest.mark.parametrize("mutation", ["blocked", "unknown_operation", "identifier_injection", "duplicate_id", "wrong_assignment_type", "unknown_expression"])
def test_generator_rejects_unknown_or_unsafe_semantics(tmp_path, mutation):
    ir = model()
    if mutation == "blocked": ir["status"] = "blocked"
    elif mutation == "unknown_operation": ir["handlers"][0]["operations"][0]["op"] = "network"
    elif mutation == "identifier_injection": ir["ui"]["children"][0]["id"] = "x;evil()"
    elif mutation == "duplicate_id": ir["ui"]["children"][0]["id"] = "go"
    elif mutation == "wrong_assignment_type": ir["handlers"][0]["operations"][0]["expr"] = {"kind": "literal", "value": 7}
    elif mutation == "unknown_expression": ir["handlers"][0]["operations"][0]["expr"] = {"kind": "raw_code", "value": "evil()"}
    with pytest.raises(Unsupported): generate_project(ir, tmp_path / "generated")
    assert not (tmp_path / "generated").exists()


def test_generated_project_refuses_overwrite_and_does_not_claim_build(tmp_path):
    output = generate_project(model(), tmp_path / "project")
    import json
    status = json.loads((output / "MIGRATION_STATUS.json").read_text())
    assert status["harmony_build"] == status["device_behavior_comparison"] == "not_run"
    with pytest.raises(FileExistsError): generate_project(model(), output)


def test_set_text_is_a_snapshot_not_a_live_binding():
    ir = model()
    ir["state"] = [{"name": "count", "type": "int", "initial": 7}]
    ir["on_start"] = [{"op": "set_text", "target": "result", "expr": {"kind": "to_string", "expr": {"kind": "state", "name": "count"}}}]
    ir["handlers"][0]["operations"] = [{"op": "assign", "target": "count", "expr": {"kind": "literal", "value": 10}}]
    trace = run_trace(ir, [{"click": "go"}])
    assert trace["snapshots"][-1]["state"]["count"] == 10
    assert trace["snapshots"][-1]["text"]["result"] == "7"
