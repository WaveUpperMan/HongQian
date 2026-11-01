"""Independent HOST Java/Node checks for emitted decimal parsing semantics."""
import base64
import json
import re
import shutil
import subprocess

import pytest

from hongqian.codegen import render_page
from hongqian.semantics import JAVA_DIGIT_STARTS, BehaviorError, parse_int


@pytest.mark.parametrize("text,value", [("１２", 12), ("١٢", 12), ("-２１４７４８３６４８", -2147483648),
                                       ("+१२", 12), ("1٢３", 123), ("-0", 0), ("0" * 6000 + "1", 1)])
def test_java_decimal_inputs(text, value):
    assert parse_int(text) == value


@pytest.mark.parametrize("text", ["²", "Ⅻ", "一", "𝟙𝟚", "−12", "+", "-", "２１４７４８３６４８"])
def test_java_rejects_non_decimal_chars_and_overflow(text):
    with pytest.raises(BehaviorError):
        parse_int(text)


def test_original_java_and_emitted_helper_agree(tmp_path):
    if not shutil.which("java") or not shutil.which("node"):
        pytest.skip("Java and Node required for independent host reference")
    cases = [chr(start + 1) + chr(start + 2) for start in JAVA_DIGIT_STARTS]
    cases += ["１２", "١٢", "-２１４７４８３６４８", "2147483647", "2147483648", "-2147483649",
              "²", "Ⅻ", "一", "𝟙𝟚", "−12", "+", "-", "", " 1", "0x10", "0" * 6000 + "1"]
    source = tmp_path / "ParseProbe.java"
    source.write_text('''import java.io.*; import java.nio.charset.StandardCharsets; import java.util.Base64;
public class ParseProbe { public static void main(String[] args) throws Exception {
 BufferedReader reader=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8));
 String line; while((line=reader.readLine())!=null) {
  String value=new String(Base64.getDecoder().decode(line),StandardCharsets.UTF_8);
  try {System.out.println(Integer.parseInt(value));} catch(NumberFormatException e){System.out.println("error");}
 } }}''', encoding="utf-8")
    proc = subprocess.run(["java", str(source)], input="\n".join(base64.b64encode(s.encode()).decode() for s in cases) + "\n",
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert proc.returncode == 0, proc.stderr
    reference = ["error" if s == "error" else int(s) for s in proc.stdout.splitlines()]
    ir = {"schema_version": "0.1", "source": {"sha256": "a" * 64}, "status": "supported", "state": [],
          "ui": {"type": "column", "id": "root", "children": []}, "handlers": [], "on_start": [], "diagnostics": []}
    helper = render_page(ir).split("@Entry", 1)[0]
    helper = re.sub(r":\s*(number|string|boolean|void)\b", "", helper)
    script = tmp_path / "probe.js"
    script.write_text(helper + "\nconsole.log(JSON.stringify(" + json.dumps(cases, ensure_ascii=True) +
                      ".map(s => { try { return JavaInt.parse(s); } catch(e) { return 'error'; } })));", encoding="utf-8")
    node = subprocess.run(["node", str(script)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert node.returncode == 0, node.stderr
    interpreted = []
    for text in cases:
        try:
            interpreted.append(parse_int(text))
        except BehaviorError:
            interpreted.append("error")
    assert interpreted == reference == json.loads(node.stdout)
