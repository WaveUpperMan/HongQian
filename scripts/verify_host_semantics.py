"""Independent HOST-only comparison: original JVM class vs generated handler JS.

The JVM uses narrow Android API stubs. The generated ArkTS handler subset is
executed in Node/V8 after removing type/decorator syntax. This exercises actual
emitted arithmetic/event code, but neither side is a real mobile device runtime.
"""
from pathlib import Path
import argparse
import base64
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hongqian.frontend import analyze_apk
from hongqian.codegen import render_page, generate_project
from hongqian.semantics import run_trace

STUBS = {
    "android/os/Bundle.java": "package android.os; public class Bundle {}",
    "android/view/View.java": "package android.view; public class View {}",
    "android/widget/TextView.java": "package android.widget; public class TextView extends android.view.View { private CharSequence text=\"\"; public void setText(CharSequence s){text=s;} public CharSequence getText(){return text;} }",
    "android/text/Editable.java": "package android.text; public interface Editable extends CharSequence {}",
    "android/widget/EditText.java": "package android.widget; public class EditText extends TextView { public android.text.Editable getText(){ final String s=super.getText().toString(); return new android.text.Editable(){ public int length(){return s.length();} public char charAt(int i){return s.charAt(i);} public CharSequence subSequence(int a,int b){return s.subSequence(a,b);} public String toString(){return s;} };} }",
    "android/app/Activity.java": "package android.app; public class Activity { public static java.util.Map<Integer,android.widget.EditText> views=new java.util.HashMap<>(); public void onCreate(android.os.Bundle b){} public void setContentView(int n){} public android.view.View findViewById(int id){return views.computeIfAbsent(id,k->new android.widget.EditText());} }",
    "Oracle.java": '''import java.lang.reflect.*;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
public class Oracle {
 static int id(Class<?> ids,String n)throws Exception{return ids.getField(n).getInt(null);}
 static String decode(String s){return new String(Base64.getDecoder().decode(s),StandardCharsets.UTF_8);}
 static void snapshot(Object a,Class<?> ids)throws Exception{
  android.widget.TextView t=(android.widget.TextView)((android.app.Activity)a).findViewById(id(ids,"result"));
  System.out.println("HQ:"+Base64.getEncoder().encodeToString(t.getText().toString().getBytes(StandardCharsets.UTF_8)));
 }
 public static void main(String[] args)throws Exception{
  Class<?> c=Class.forName(args[0]);Class<?> ids=Class.forName(c.getPackage().getName()+".R$id");
  Object a=c.getConstructor().newInstance();int i=1;
  for(;i<args.length&&args[i].startsWith("init:");i++){
   String[] p=args[i].split(":",3);((android.widget.TextView)((android.app.Activity)a).findViewById(id(ids,p[1]))).setText(decode(p[2]));
  }
  c.getMethod("onCreate",android.os.Bundle.class).invoke(a,new android.os.Bundle());snapshot(a,ids);
  for(;i<args.length;i++){
   String[] p=args[i].split(":",3);
   if(p[0].equals("input")){((android.widget.TextView)((android.app.Activity)a).findViewById(id(ids,p[1]))).setText(decode(p[2]));}
   else{c.getMethod(p[1],android.view.View.class).invoke(a,new android.view.View());}
   snapshot(a,ids);
  }
 }
}'''
}

CASES = {
    "counter": [[{"click": "increment"}, {"click": "increment"}, {"click": "reset"}]],
    "counter_variant": [[{"click": "increment"}, {"click": "increment"}, {"click": "reset"}]],
    "echo": [[{"input": "input", "text": "鸿蒙 + \\\""}, {"click": "echo"}], [{"input": "input", "text": ""}, {"click": "echo"}]],
    "sum": [[{"input": "left", "text": "-7"}, {"input": "right", "text": "10"}, {"click": "add"}],
            [{"input": "left", "text": "2147483647"}, {"input": "right", "text": "1"}, {"click": "add"}],
            [{"input": "left", "text": " 1"}, {"click": "add"}]]
}


def run(command, cwd=ROOT):
    return subprocess.run([str(x) for x in command], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)


def b64(text): return base64.b64encode(text.encode()).decode()


def verify(output=None):
    work = Path(output).resolve() if output else ROOT / "artifacts/host-comparison"
    if work.exists():
        raise FileExistsError('Choose a fresh --out directory to preserve prior comparisons')
    source = work / "java-stubs"
    classes = work / "stub-classes"
    classes.mkdir(parents=True, exist_ok=True)
    for name, text in STUBS.items():
        p = source / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    cp = run(["javac", "-encoding", "UTF-8", "-d", classes, *source.rglob("*.java")])
    if cp.returncode: raise RuntimeError(cp.stderr)
    results = []
    ns = "{http://schemas.android.com/apk/res/android}"
    for name, cases in CASES.items():
        # Only the converter invocation below receives the APK. Sources and
        # class files are read by this separate test oracle, not the converter.
        ir = analyze_apk(ROOT / "artifacts/apks" / (name + ".apk"))
        if ir["status"] != "supported": raise RuntimeError(ir["diagnostics"])
        out = work / name
        out.mkdir(exist_ok=True)
        (out / "ir.json").write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")
        project = out / "harmony"
        if not project.exists(): generate_project(ir, project)
        page = render_page(ir)
        core = page.split("  build() {", 1)[0] + "}\n"
        core = core.replace("@Entry\n", "").replace("@Component\n", "").replace("struct Index", "class Index").replace("@State ", "").replace("private ", "")
        core = re.sub(r":\s*(number|string|boolean|void)\b", "", core)
        original_layout = ET.parse(ROOT / "fixtures/android" / name / "res/layout/main.xml").getroot()
        nodes = [n for n in original_layout.iter() if n.get(ns + "id")]
        initial = ["init:" + n.attrib[ns + "id"].split("/")[-1] + ":" + b64(n.get(ns + "text", "")) for n in nodes if n.tag != "LinearLayout"]
        callbacks = {n.attrib[ns + "id"].split("/")[-1]: n.attrib[ns + "onClick"] for n in nodes if ns + "onClick" in n.attrib}
        for case_no, actions in enumerate(cases):
            args = []
            for a in actions:
                args.append("input:" + a["input"] + ":" + b64(a["text"]) if "input" in a else "click:" + callbacks[a["click"]])
            reference = run(["java", "-cp", str(classes) + ";" + str(ROOT / "artifacts/android-build" / name / "classes"), "Oracle", ir["source"]["activity"], *initial, *args])
            script = out / (f"case-{case_no}.js")
            js = core + "\nconst actions = " + json.dumps(actions, ensure_ascii=False) + ";\n"
            js += "const p = new Index(); p.aboutToAppear(); const snapshots = [p.w_result];\n"
            js += "for (const a of actions) { if ('input' in a) p['w_'+a.input] = a.text; else p['h_'+a.click](); snapshots.push(p.w_result); }\nconsole.log(JSON.stringify(snapshots));\n"
            script.write_text(js, encoding="utf-8")
            emitted = run(["node", script])
            java_values = [base64.b64decode(line[3:]).decode() for line in reference.stdout.splitlines() if line.startswith("HQ:")]
            js_values = json.loads(emitted.stdout) if emitted.returncode == 0 else None
            error_parity = (reference.returncode != 0 and emitted.returncode != 0 and
                            "NumberFormatException" in reference.stderr and "NumberFormatException" in emitted.stderr)
            matches = error_parity or (reference.returncode == emitted.returncode == 0 and java_values == js_values)
            result = {"fixture": name, "case": case_no, "source_apk_sha256": ir["source"]["sha256"], "actions": actions,
                      "reference": "original_javac_classes_with_narrow_android_stubs", "generated": "emitted_handler_subset_on_node_v8",
                      "reference_exit": reference.returncode, "generated_exit": emitted.returncode,
                      "reference_snapshots": java_values, "generated_snapshots": js_values, "both_raise": error_parity, "passed": matches}
            (out / f"case-{case_no}-reference.log").write_text(reference.stdout + reference.stderr, encoding="utf-8")
            (out / f"case-{case_no}-generated.log").write_text(emitted.stdout + emitted.stderr, encoding="utf-8")
            results.append(result)
            if not matches: raise AssertionError(result)
    summary = {"scope": "HOST_ONLY: neither Android nor HarmonyOS device execution", "real_device_comparison": False,
               "independent_app_families": 3, "counter_variants": 1, "trace_cases": len(results), "passed": all(r["passed"] for r in results), "results": results}
    (work / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', help='Fresh evidence directory; default artifacts/host-comparison')
    verify(parser.parse_args().out)
