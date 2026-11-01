"""Challenge harness checks; never convert an APK or operate a device."""
import importlib.util
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/validate_sealed_challenges.py"
SPEC = importlib.util.spec_from_file_location("challenge_validation", SCRIPT)
validation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(validation)


LAYOUT = {"type": "column", "id": "root", "children": [
    {"type": "text", "id": "heading", "text": "Archive"},
    {"type": "input", "id": "draft", "text": "initial"},
    {"type": "text", "id": "result", "text": "pending"},
    {"type": "button", "id": "save", "text": "Save", "on_click": "remember"},
]}


def step(action=None):
    return {"action": action or {"type": "start"}, "state": {"count": 1, "saved": "before"},
            "widgets": {"draft": "edited", "result": "before"}}


def actual():
    return {"state": {"count": 1, "saved": "before"},
            "text": {"heading": "Archive", "draft": "edited", "result": "before", "save": "Save"}}


def test_empty_unicode_and_click_ids_survive_normalization():
    trace = [step(), step({"type": "input", "target": "draft", "value": ""}),
             step({"type": "input", "target": "draft", "value": "海风🌊"}),
             step({"type": "click", "target": "save"})]
    assert validation.normalize_actions(trace) == [
        {"input": "draft", "text": ""}, {"input": "draft", "text": "海风🌊"}, {"click": "save"}]


@pytest.mark.parametrize("trace", [[], [step({"type": "click", "target": "save"})],
    [step(), step()], [step(), step({"type": "click", "target": "save", "callback": "injected"})]])
def test_malformed_or_restarted_oracles_are_rejected(trace):
    with pytest.raises(ValueError):
        validation.normalize_actions(trace)


@pytest.mark.parametrize("mutation,section,key", [
    (lambda snapshot: snapshot["state"].update(count=2), "state", "count"),
    (lambda snapshot: snapshot["state"].update(count=True), "state", "count"),
    (lambda snapshot: snapshot["state"].pop("saved"), "state", "saved"),
    (lambda snapshot: snapshot["text"].update(result="edited"), "widgets", "result"),
    (lambda snapshot: snapshot["text"].update(heading="wrong static heading"), "widgets", "heading"),
    (lambda snapshot: snapshot["text"].update(unexpected="extra"), "widgets", "unexpected"),
])
def test_snapshot_mismatches_cover_state_types_saved_text_and_static_ui(mutation, section, key):
    snapshot = actual()
    mutation(snapshot)
    result = validation.compare_snapshots([step()], [snapshot], LAYOUT)
    assert not result["passed"]
    assert key in result["mismatches"][0][section]


def test_matching_snapshot_and_missing_suffix_have_distinct_results():
    assert validation.compare_snapshots([step()], [actual()], LAYOUT)["passed"]
    result = validation.compare_snapshots([step(), step({"type": "click", "target": "save"})], [actual()], LAYOUT)
    assert not result["passed"] and result["compared_snapshots"] == 1
    assert result["mismatches"] == [{"error": "snapshot_count", "expected": 2, "actual": 1}]


def test_oracle_cannot_observe_unknown_or_container_widgets():
    for unknown in ("absent", "root"):
        expected = step()
        expected["widgets"][unknown] = "injected"
        with pytest.raises(ValueError, match="unknown/non-text"):
            validation.expected_widgets(LAYOUT, expected)


def test_layout_preserves_nested_order_and_callback_binding():
    changed = {**LAYOUT, "children": [*LAYOUT["children"][:-1], {**LAYOUT["children"][-1], "on_click": "wrong"}]}
    assert validation.canonical_layout(LAYOUT) != validation.canonical_layout(changed)


def test_utf8_transport_does_not_put_user_text_into_a_shell_command(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(validation, "fill_empty", lambda *args: None)
    class Device:
        token, sequence = "abc123", 10
        def run(self, *args, **kwargs):
            calls.append(args)
    text = '海风🌊; "quoted" $(must-not-run)'
    validation.fill_utf8_file(Device(), None, tmp_path, "org.test", "input", text)
    assert next(tmp_path.glob("*.txt")).read_bytes() == text.encode("utf-8")
    assert calls[0][0:2] == ("file", "send")
    assert calls[1] == ("shell", 'uitest uiInput text "$(cat /data/local/tmp/hongqian-abc123-0011-input.txt)"')
    assert text not in calls[1][1]
