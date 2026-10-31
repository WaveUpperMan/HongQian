from pathlib import Path
import shutil
import pytest
from hongqian.frontend import ROOT, analyze_decoded
from hongqian.semantics import validate_ir, Unsupported


@pytest.mark.parametrize("bad", [None, [], {}, {"schema_version": "0.1", "status": "supported", "diagnostics": [None]}])
def test_malformed_ir_is_rejected(bad):
    with pytest.raises(Unsupported): validate_ir(bad)


@pytest.mark.parametrize("modification", ["synchronized_handler", "initializer", "hidden_super_argument", "widget_initializer", "invalid_cast", "second_layout"])
def test_frontend_does_not_drop_unmodeled_side_effects(tmp_path, modification):
    original = ROOT / "artifacts/decoded-counter"
    if not original.exists(): pytest.skip("Decode counter APK first")
    decoded = tmp_path / "decoded"
    shutil.copytree(original, decoded)
    source = decoded / "sources/org/hongqian/fixture/counter/MainActivity.java"
    text = source.read_text(encoding="utf-8")
    if modification == "synchronized_handler": text = text.replace("public void reset(View view) {", "public synchronized void reset(View view) {")
    elif modification == "initializer": text = text.replace("private int count = 7;", "private int count = 7;\n{ count = 999; }")
    elif modification == "hidden_super_argument": text = text.replace("super.onCreate(bundle);", "super.onCreate(sideEffect());")
    elif modification == "widget_initializer": text = text.replace("private TextView result;", "private TextView result = new TextView(this);")
    elif modification == "invalid_cast": text = text.replace("(TextView) findViewById", "(Button) findViewById")
    elif modification == "second_layout": text = text.replace("setContentView(R.layout.main);", "setContentView(R.layout.main); setContentView(R.layout.main);")
    source.write_text(text, encoding="utf-8")
    ir = analyze_decoded(decoded)
    assert ir["status"] == "blocked", ir
