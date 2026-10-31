"""Build real binary-resource/DEX APKs with pinned Android build tools.

Fixture Java/XML is used only here and as an oracle; the converter gets APKs.
No Android application code is executed by this script.
"""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def build(name, initial=7, delta=3):
    build_tools = ROOT / "tools/android/build-tools/android-16"
    platform = ROOT / "tools/android/platforms/android-35/android.jar"
    if not (build_tools / "aapt2.exe").exists() or not platform.exists():
        raise RuntimeError("Run scripts/bootstrap_tools.py first")
    root = ROOT / "fixtures/android" / name
    work = ROOT / "artifacts/android-build" / name
    for path in [root / "res/layout", root / "res/values", root / "src", work / "generated", work / "classes", work / "dex"]:
        path.mkdir(parents=True, exist_ok=True)
    package = "org.hongqian.fixture." + name
    service = '<service android:name=".BackgroundService" />' if name == "unsupported_service" else ""
    manifest = f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{package}"><application android:label="HQ {name}" android:theme="@android:style/Theme.Material.Light.NoActionBar"><activity android:name=".MainActivity" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity>{service}</application></manifest>'''
    common = '''package PACKAGE;
import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.widget.TextView;
import android.widget.EditText;
public class MainActivity extends Activity {
BODY
}
'''
    if name in {"counter", "counter_variant", "unsupported_service"}:
        body = f'''private int count = {initial};
private TextView result;
@Override public void onCreate(Bundle state) {{ super.onCreate(state); setContentView(R.layout.main); result = (TextView)findViewById(R.id.result); result.setText(String.valueOf(count)); }}
public void increment(View view) {{ count = count + {delta}; result.setText(String.valueOf(count)); }}
public void reset(View view) {{ count = {initial}; result.setText(String.valueOf(count)); }}'''
        controls = '''<TextView android:id="@+id/result" android:text="0" android:layout_width="match_parent" android:layout_height="wrap_content"/><Button android:id="@+id/increment" android:text="Add" android:onClick="increment" android:layout_width="match_parent" android:layout_height="wrap_content"/><Button android:id="@+id/reset" android:text="Reset" android:onClick="reset" android:layout_width="match_parent" android:layout_height="wrap_content"/>'''
    elif name == "echo":
        body = '''private TextView result;
private EditText input;
@Override public void onCreate(Bundle state) { super.onCreate(state); setContentView(R.layout.main); result = (TextView)findViewById(R.id.result); input = (EditText)findViewById(R.id.input); }
public void echo(View view) { result.setText("Hello, " + input.getText().toString()); }'''
        controls = '''<EditText android:id="@+id/input" android:text="" android:layout_width="match_parent" android:layout_height="wrap_content"/><Button android:id="@+id/echo" android:text="Echo" android:onClick="echo" android:layout_width="match_parent" android:layout_height="wrap_content"/><TextView android:id="@+id/result" android:text="Ready" android:layout_width="match_parent" android:layout_height="wrap_content"/>'''
    elif name == "sum":
        body = '''private TextView result;
private EditText left;
private EditText right;
@Override public void onCreate(Bundle state) { super.onCreate(state); setContentView(R.layout.main); result = (TextView)findViewById(R.id.result); left = (EditText)findViewById(R.id.left); right = (EditText)findViewById(R.id.right); }
public void add(View view) { result.setText(String.valueOf(Integer.parseInt(left.getText().toString()) + Integer.parseInt(right.getText().toString()))); }'''
        controls = '''<EditText android:id="@+id/left" android:text="0" android:layout_width="match_parent" android:layout_height="wrap_content"/><EditText android:id="@+id/right" android:text="0" android:layout_width="match_parent" android:layout_height="wrap_content"/><Button android:id="@+id/add" android:text="Sum" android:onClick="add" android:layout_width="match_parent" android:layout_height="wrap_content"/><TextView android:id="@+id/result" android:text="0" android:layout_width="match_parent" android:layout_height="wrap_content"/>'''
    else:
        raise ValueError(name)
    source = common.replace("PACKAGE", package).replace("BODY", body)
    layout = '<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android" android:id="@+id/root" android:orientation="vertical" android:layout_width="match_parent" android:layout_height="match_parent">' + controls + '</LinearLayout>'
    (root / "AndroidManifest.xml").write_text(manifest, encoding="utf-8")
    (root / "res/layout/main.xml").write_text(layout, encoding="utf-8")
    (root / "src/MainActivity.java").write_text(source, encoding="utf-8")
    log = []
    def run(args):
        # Android's Windows aapt2 rejects non-ASCII absolute paths. Relative
        # arguments keep the original Chinese workspace in place.
        command = [str(a.relative_to(ROOT)) if isinstance(a, Path) and a.is_relative_to(ROOT) else str(a) for a in args]
        cp = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        log.append({"command": command, "returncode": cp.returncode, "stdout": cp.stdout, "stderr": cp.stderr})
        if cp.returncode:
            (work / "build-log.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
            raise RuntimeError(cp.stderr or cp.stdout)
    run([build_tools / "aapt2.exe", "compile", "--dir", root / "res", "-o", work / "resources.zip"])
    run([build_tools / "aapt2.exe", "link", "-o", work / "unsigned.apk", "--manifest", root / "AndroidManifest.xml", "-I", platform, "--java", work / "generated", "--min-sdk-version", "21", "--target-sdk-version", "28", work / "resources.zip"])
    java_sources = list((work / "generated").rglob("*.java")) + [root / "src/MainActivity.java"]
    if service:
        s = root / "src/BackgroundService.java"
        s.write_text(f'package {package}; public class BackgroundService extends android.app.Service {{ public android.os.IBinder onBind(android.content.Intent i) {{ return null; }} }}', encoding="utf-8")
        java_sources.append(s)
    run(["javac", "-encoding", "UTF-8", "-source", "8", "-target", "8", "-classpath", platform, "-d", work / "classes", *java_sources])
    run(["java", "-cp", build_tools / "lib/d8.jar", "com.android.tools.r8.D8", "--lib", platform, "--min-api", "21", "--output", work / "dex", *list((work / "classes").rglob("*.class"))])
    output = ROOT / "artifacts/apks" / f"{name}.apk"
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(work / "unsigned.apk", output)
    with zipfile.ZipFile(output, "a") as z:
        z.write(work / "dex/classes.dex", "classes.dex")
    # Self-generated fixture key only. This is not a HarmonyOS signing credential.
    key = ROOT / "tools/android/fixture-debug.p12"
    if not key.exists():
        run(["keytool", "-genkeypair", "-keystore", key, "-storepass", "android", "-keypass", "android", "-alias", "fixture", "-keyalg", "RSA", "-keysize", "2048", "-validity", "3650", "-dname", "CN=HongQian Test Fixture"])
    run(["jarsigner", "-keystore", key, "-storepass", "android", "-keypass", "android", output, "fixture"])
    with zipfile.ZipFile(output) as z:
        assert z.read("classes.dex").startswith(b"dex\n")
        assert not z.read("AndroidManifest.xml").lstrip().startswith(b"<")
    (work / "build-log.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    return {"name": name, "apk": str(output.relative_to(ROOT)), "sha256": hashlib.sha256(output.read_bytes()).hexdigest(), "bytes": output.stat().st_size}


if __name__ == "__main__":
    results = [build("counter"), build("echo"), build("sum"), build("counter_variant", initial=12, delta=-2), build("unsupported_service")]
    (ROOT / "artifacts/apks/manifest.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
