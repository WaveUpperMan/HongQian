"""Independent host oracle from unmodified anDOF v1.3 APK JADX source, never IR.

Compiles the freshly decompiled anDOF.java, Settings.java, Lenses.java, Data.java,
and R.java in JDK 21 (Locale.US) against narrow Android API stubs supporting
multi-Activity explicit Intent + finish() replacement, onPause() persistence,
SeekBar progress/max/visibility, ListActivity/ListView selection, OptionsMenu,
onKeyDown(KEYCODE_BACK), Toast, and SharedPreferences.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

EXPECTED_APK_SHA256 = "aaff2698bb6b5afb4ceafa7610b75425a3892ac5cb6dcdf7a9490d43d5dec91b"
ANDROID = "{http://schemas.android.com/apk/res/android}"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def unescape_android_xml_text(text: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt in ("\\", '"', "'"):
                out.append(nxt)
                i += 2
                continue
            if nxt == "n":
                out.append("\n")
                i += 2
                continue
            if nxt == "t":
                out.append("\t")
                i += 2
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decoded", required=True, help="Fresh JADX --no-debug-info output from org.quovadit.apps.andof_9.apk")
    parser.add_argument("--out", required=True, help="New evidence directory; use an ASCII path on D: locally")
    parser.add_argument("--write-frozen", action="store_true", help="Write ui-oracle.json next to this script (only for initial freeze)")
    args = parser.parse_args()

    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    work = out / "work"
    decode = Path(args.decoded).resolve()
    pkg_dir = decode / "sources/org/quovadit/apps/andof"
    res_dir = decode / "resources"
    src = work / "source"
    classes = work / "classes"
    classes.mkdir(parents=True, exist_ok=False)

    commands = []

    def run(argv, stdin=None):
        cp = subprocess.run(list(map(str, argv)), input=stdin, text=True, capture_output=True, encoding="utf-8", errors="replace", timeout=90)
        idx = len(commands) + 1
        (out / f"command-{idx:02d}.stdout.log").write_text(cp.stdout, encoding="utf-8")
        (out / f"command-{idx:02d}.stderr.log").write_text(cp.stderr, encoding="utf-8")
        commands.append({
            "argv": list(map(str, argv)),
            "returncode": cp.returncode,
            "stdin_sha256": hashlib.sha256(stdin.encode("utf-8")).hexdigest() if stdin is not None else None,
            "stdout_sha256": hashlib.sha256(cp.stdout.encode("utf-8")).hexdigest(),
            "stderr_sha256": hashlib.sha256(cp.stderr.encode("utf-8")).hexdigest(),
        })
        (out / "commands.json").write_text(json.dumps(commands, indent=2) + "\n", encoding="utf-8")
        if cp.returncode:
            raise RuntimeError(f"Reference command failed ({cp.returncode}): {cp.stderr}")
        return cp.stdout

    stubs = {
        "android/os/Bundle.java": "package android.os;\npublic class Bundle {}\n",
        "android/net/Uri.java": (
            "package android.net;\n"
            "public class Uri {\n"
            "  public final String value;\n"
            "  private Uri(String v) { this.value = v; }\n"
            "  public static Uri parse(String s) { return new Uri(s); }\n"
            "  @Override public String toString() { return value; }\n"
            "}\n"
        ),
        "android/content/SharedPreferences.java": (
            "package android.content;\n"
            "public interface SharedPreferences {\n"
            "  interface Editor {\n"
            "    Editor putInt(String key, int value);\n"
            "    boolean commit();\n"
            "    void apply();\n"
            "  }\n"
            "  int getInt(String key, int defValue);\n"
            "  Editor edit();\n"
            "}\n"
        ),
        "android/content/res/Resources.java": (
            "package android.content.res;\n"
            "import java.util.*;\n"
            "public class Resources {\n"
            "  private final Map<Integer, String> strings;\n"
            "  public Resources(Map<Integer, String> strings) { this.strings = strings; }\n"
            "  public String getString(int id) { return strings.getOrDefault(id, \"\"); }\n"
            "}\n"
        ),
        "android/content/Context.java": (
            "package android.content;\n"
            "import android.content.res.Resources;\n"
            "import java.util.*;\n"
            "public class Context {\n"
            "  public static final Map<String, Map<String, Object>> PREF_STORES = new HashMap<>();\n"
            "  public static Map<Integer, String> STRINGS = new HashMap<>();\n"
            "  public Resources getResources() { return new Resources(STRINGS); }\n"
            "  public String getString(int id) { return STRINGS.getOrDefault(id, \"\"); }\n"
            "  public Context getApplicationContext() { return this; }\n"
            "  public SharedPreferences getSharedPreferences(String name, int mode) {\n"
            "    Map<String, Object> store = PREF_STORES.computeIfAbsent(name, k -> new HashMap<>());\n"
            "    return new SharedPreferences() {\n"
            "      @Override public int getInt(String key, int def) {\n"
            "        Object v = store.get(key);\n"
            "        return v instanceof Integer ? (Integer) v : def;\n"
            "      }\n"
            "      @Override public Editor edit() {\n"
            "        Map<String, Object> pending = new HashMap<>();\n"
            "        return new Editor() {\n"
            "          @Override public Editor putInt(String key, int value) { pending.put(key, value); return this; }\n"
            "          @Override public boolean commit() { store.putAll(pending); return true; }\n"
            "          @Override public void apply() { store.putAll(pending); }\n"
            "        };\n"
            "      }\n"
            "    };\n"
            "  }\n"
            "}\n"
        ),
        "android/content/Intent.java": (
            "package android.content;\n"
            "import android.net.Uri;\n"
            "public class Intent {\n"
            "  public Class<?> targetClass;\n"
            "  public String action;\n"
            "  public Uri data;\n"
            "  public Intent(Context ctx, Class<?> cls) { this.targetClass = cls; }\n"
            "  public Intent(String action, Uri data) { this.action = action; this.data = data; }\n"
            "}\n"
        ),
        "android/view/KeyEvent.java": "package android.view;\npublic class KeyEvent {}\n",
        "android/view/Menu.java": "package android.view;\npublic interface Menu {}\n",
        "android/view/MenuInflater.java": (
            "package android.view;\n"
            "public class MenuInflater {\n"
            "  public int inflatedMenuId = 0;\n"
            "  public void inflate(int id, Menu menu) { this.inflatedMenuId = id; }\n"
            "}\n"
        ),
        "android/view/MenuItem.java": (
            "package android.view;\n"
            "public class MenuItem {\n"
            "  private final int id;\n"
            "  public MenuItem(int id) { this.id = id; }\n"
            "  public int getItemId() { return id; }\n"
            "}\n"
        ),
        "android/view/View.java": (
            "package android.view;\n"
            "public class View {\n"
            "  public static final int VISIBLE = 0;\n"
            "  public static final int INVISIBLE = 4;\n"
            "  public static final int GONE = 8;\n"
            "  public final String name;\n"
            "  public int visibility = VISIBLE;\n"
            "  public View(String name) { this.name = name; }\n"
            "  public void setVisibility(int v) { this.visibility = v; }\n"
            "  public int getVisibility() { return visibility; }\n"
            "}\n"
        ),
        "android/widget/TextView.java": (
            "package android.widget;\n"
            "import android.view.View;\n"
            "public class TextView extends View {\n"
            "  protected String text;\n"
            "  public TextView(String name, String text) { super(name); this.text = text == null ? \"\" : text; }\n"
            "  public void setText(CharSequence t) { this.text = t == null ? \"\" : t.toString(); }\n"
            "  public String getTextString() { return text; }\n"
            "}\n"
        ),
        "android/widget/Button.java": (
            "package android.widget;\n"
            "public class Button extends TextView {\n"
            "  public Button(String name, String text) { super(name, text); }\n"
            "}\n"
        ),
        "android/widget/SeekBar.java": (
            "package android.widget;\n"
            "import android.view.View;\n"
            "public class SeekBar extends View {\n"
            "  public interface OnSeekBarChangeListener {\n"
            "    void onProgressChanged(SeekBar seekBar, int progress, boolean fromUser);\n"
            "    void onStartTrackingTouch(SeekBar seekBar);\n"
            "    void onStopTrackingTouch(SeekBar seekBar);\n"
            "  }\n"
            "  private int max = 100;\n"
            "  private int progress = 0;\n"
            "  private OnSeekBarChangeListener listener;\n"
            "  public SeekBar(String name) { super(name); }\n"
            "  public void setMax(int m) { this.max = m; if (this.progress > m) this.progress = m; }\n"
            "  public int getMax() { return this.max; }\n"
            "  public void setProgress(int p) {\n"
            "    int clamped = Math.max(0, Math.min(max, p));\n"
            "    boolean changed = clamped != this.progress;\n"
            "    this.progress = clamped;\n"
            "    if (changed && listener != null) listener.onProgressChanged(this, this.progress, false);\n"
            "  }\n"
            "  public int getProgress() { return this.progress; }\n"
            "  public void setOnSeekBarChangeListener(OnSeekBarChangeListener l) { this.listener = l; }\n"
            "  public void seekFromUser(int p) {\n"
            "    int clamped = Math.max(0, Math.min(max, p));\n"
            "    this.progress = clamped;\n"
            "    if (listener != null) listener.onProgressChanged(this, this.progress, true);\n"
            "  }\n"
            "}\n"
        ),
        "android/widget/AdapterView.java": (
            "package android.widget;\n"
            "import android.view.View;\n"
            "public class AdapterView<T> extends View {\n"
            "  public interface OnItemClickListener {\n"
            "    void onItemClick(AdapterView<?> parent, View view, int position, long id);\n"
            "  }\n"
            "  public OnItemClickListener itemClickListener;\n"
            "  public AdapterView(String name) { super(name); }\n"
            "  public void setOnItemClickListener(OnItemClickListener l) { this.itemClickListener = l; }\n"
            "}\n"
        ),
        "android/widget/ArrayAdapter.java": (
            "package android.widget;\n"
            "import android.content.Context;\n"
            "public class ArrayAdapter<T> {\n"
            "  public final T[] items;\n"
            "  public ArrayAdapter(Context ctx, int resId, T[] items) { this.items = items; }\n"
            "}\n"
        ),
        "android/widget/ListView.java": (
            "package android.widget;\n"
            "public class ListView extends AdapterView<Object> {\n"
            "  public int selectedIndex = 0;\n"
            "  public boolean textFilterEnabled = false;\n"
            "  public String[] items = new String[0];\n"
            "  public ListView(String name) { super(name); }\n"
            "  public void setSelection(int pos) { this.selectedIndex = pos; }\n"
            "  public void setTextFilterEnabled(boolean b) { this.textFilterEnabled = b; }\n"
            "  public void clickItem(int pos) {\n"
            "    if (pos < 0 || pos >= items.length) throw new IndexOutOfBoundsException(\"pos=\" + pos);\n"
            "    if (itemClickListener != null) itemClickListener.onItemClick(this, null, pos, pos);\n"
            "  }\n"
            "}\n"
        ),
        "android/widget/Toast.java": (
            "package android.widget;\n"
            "import android.content.Context;\n"
            "public class Toast {\n"
            "  public static String LAST_TOAST = null;\n"
            "  private final String msg;\n"
            "  private Toast(String msg) { this.msg = msg; }\n"
            "  public static Toast makeText(Context ctx, CharSequence text, int duration) {\n"
            "    return new Toast(text == null ? \"\" : text.toString());\n"
            "  }\n"
            "  public void show() { LAST_TOAST = msg; }\n"
            "}\n"
        ),
        "android/R.java": (
            "package android;\n"
            "public final class R {\n"
            "  public static final class layout { public static final int simple_list_item_1 = 17367043; }\n"
            "}\n"
        ),
        "android/app/Activity.java": (
            "package android.app;\n"
            "import android.content.Context;\n"
            "import android.content.Intent;\n"
            "import android.os.Bundle;\n"
            "import android.view.*;\n"
            "import java.util.*;\n"
            "public class Activity extends Context {\n"
            "  public final Map<Integer, View> views = new LinkedHashMap<>();\n"
            "  public final Map<String, View> namedViews = new LinkedHashMap<>();\n"
            "  public Intent pendingStart = null;\n"
            "  public boolean finished = false;\n"
            "  public MenuInflater menuInflater = new MenuInflater();\n"
            "  public void setContentView(int layoutId) {}\n"
            "  public void registerView(int id, String name, View v) {\n"
            "    views.put(id, v);\n"
            "    namedViews.put(name, v);\n"
            "  }\n"
            "  public View findViewById(int id) {\n"
            "    View v = views.get(id);\n"
            "    if (v == null) throw new IllegalStateException(\"Missing view id=\" + id);\n"
            "    return v;\n"
            "  }\n"
            "  public MenuInflater getMenuInflater() { return menuInflater; }\n"
            "  public void startActivity(Intent intent) { this.pendingStart = intent; }\n"
            "  public void finish() { this.finished = true; }\n"
            "  public void onCreate(Bundle b) {}\n"
            "  protected void onPause() {}\n"
            "  public void dispatchPause() { onPause(); }\n"
            "  public boolean onCreateOptionsMenu(Menu m) { return false; }\n"
            "  public boolean onOptionsItemSelected(MenuItem item) { return false; }\n"
            "  public boolean onKeyDown(int keyCode, KeyEvent event) { return false; }\n"
            "}\n"
        ),
        "android/app/ListActivity.java": (
            "package android.app;\n"
            "import android.widget.ArrayAdapter;\n"
            "import android.widget.ListView;\n"
            "public class ListActivity extends Activity {\n"
            "  public ListView listView = new ListView(\"list\");\n"
            "  public ListView getListView() { return listView; }\n"
            "  public void setListAdapter(ArrayAdapter<?> adapter) {\n"
            "    String[] out = new String[adapter.items.length];\n"
            "    for (int i = 0; i < adapter.items.length; i++) out[i] = String.valueOf(adapter.items[i]);\n"
            "    listView.items = out;\n"
            "  }\n"
            "}\n"
        ),
    }

    for rel, content in stubs.items():
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    # Copy unmodified JADX-decompiled application sources directly
    dst_pkg = src / "org/quovadit/apps/andof"
    dst_pkg.mkdir(parents=True, exist_ok=True)
    for fname in ("R.java", "Data.java", "anDOF.java", "Settings.java", "Lenses.java"):
        shutil.copy2(pkg_dir / fname, dst_pkg / fname)

    # Parse default strings and public IDs directly from decoded APK resources
    public_xml = ET.parse(res_dir / "res/values/public.xml").getroot()
    str_name_to_id: dict[str, int] = {}
    id_name_to_int: dict[str, int] = {}
    for elem in public_xml:
        t = elem.attrib.get("type")
        n = elem.attrib.get("name")
        v = elem.attrib.get("id")
        if t == "string" and n and v:
            str_name_to_id[n] = int(v, 16)
        elif t == "id" and n and v:
            id_name_to_int[n] = int(v, 16)

    strings_xml = ET.parse(res_dir / "res/values/strings.xml").getroot()
    strings_by_name: dict[str, str] = {}
    for elem in strings_xml:
        if elem.tag == "string" and "name" in elem.attrib:
            strings_by_name[elem.attrib["name"]] = unescape_android_xml_text("".join(elem.itertext()))

    # Parse menu items from res/menu/main.xml
    menu_xml = ET.parse(res_dir / "res/menu/main.xml").getroot()
    menu_items: list[tuple[str, int, str]] = []
    for item in menu_xml.findall("item"):
        raw_id = item.attrib[ANDROID + "id"].split("/")[-1]
        raw_title = item.attrib[ANDROID + "title"]
        title = strings_by_name[raw_title.split("/")[-1]] if raw_title.startswith("@string/") else raw_title
        menu_items.append((raw_id, id_name_to_int[raw_id], title))

    # Parse activity labels from AndroidManifest.xml
    manifest = ET.parse(res_dir / "AndroidManifest.xml").getroot()
    activity_labels: dict[str, str] = {}
    for act in manifest.findall("./application/activity"):
        name = act.attrib[ANDROID + "name"].rsplit(".", 1)[-1]
        raw_label = act.attrib.get(ANDROID + "label", "")
        if raw_label.startswith("@string/"):
            activity_labels[name] = strings_by_name[raw_label.split("/")[-1]]
        elif raw_label:
            activity_labels[name] = raw_label

    # Parse layout/main.xml widgets
    main_layout = ET.parse(res_dir / "res/layout/main.xml").getroot()
    main_widgets: list[tuple[str, str, int, str]] = []
    for elem in main_layout.iter():
        if elem.tag in ("TextView", "SeekBar", "Button"):
            raw_id = elem.attrib.get(ANDROID + "id", "")
            if not raw_id:
                continue
            wid = raw_id.split("/")[-1]
            raw_text = elem.attrib.get(ANDROID + "text", "")
            txt = strings_by_name[raw_text.split("/")[-1]] if raw_text.startswith("@string/") else raw_text
            main_widgets.append((elem.tag, wid, id_name_to_int[wid], txt))

    # Build Java Harness
    str_init_lines = []
    for name, sid in sorted(str_name_to_id.items()):
        if name in strings_by_name:
            str_init_lines.append(f"    Context.STRINGS.put({sid}, fromB64(\"{b64(strings_by_name[name])}\"));")

    widget_init_lines = []
    for tag, wid, nid, txt in main_widgets:
        if tag == "TextView":
            widget_init_lines.append(f"    a.registerView({nid}, \"{wid}\", new TextView(\"{wid}\", fromB64(\"{b64(txt)}\")));")
        elif tag == "SeekBar":
            widget_init_lines.append(f"    a.registerView({nid}, \"{wid}\", new SeekBar(\"{wid}\"));")
        elif tag == "Button":
            widget_init_lines.append(f"    a.registerView({nid}, \"{wid}\", new Button(\"{wid}\", fromB64(\"{b64(txt)}\")));")

    menu_id_lines = [f"    MENU_IDS.put(\"{mid}\", {nid}); MENU_TITLES.put(\"{mid}\", fromB64(\"{b64(title)}\"));" for mid, nid, title in menu_items]

    harness = (
        "import android.app.*;\n"
        "import android.content.*;\n"
        "import android.view.*;\n"
        "import android.widget.*;\n"
        "import java.nio.charset.StandardCharsets;\n"
        "import java.util.*;\n"
        "import org.quovadit.apps.andof.*;\n"
        "public class Harness {\n"
        "  static final Map<String, Integer> MENU_IDS = new LinkedHashMap<>();\n"
        "  static final Map<String, String> MENU_TITLES = new LinkedHashMap<>();\n"
        "  static String fromB64(String s) { return new String(Base64.getDecoder().decode(s), StandardCharsets.UTF_8); }\n"
        "  static String toB64(String s) { return Base64.getEncoder().encodeToString((s == null ? \"\" : s).getBytes(StandardCharsets.UTF_8)); }\n"
        "  static Activity current;\n"
        "  static String currentPage;\n"
        "  static void launch(Class<?> cls) {\n"
        "    if (cls == anDOF.class) {\n"
        "      anDOF a = new anDOF();\n"
        + "\n".join(widget_init_lines) + "\n"
        "      current = a;\n"
        "      currentPage = \"anDOF\";\n"
        "      a.onCreate(null);\n"
        "      a.onCreateOptionsMenu(new Menu() {});\n"
        "    } else if (cls == Settings.class) {\n"
        "      Settings s = new Settings();\n"
        "      current = s;\n"
        "      currentPage = \"Settings\";\n"
        "      s.onCreate(null);\n"
        "    } else if (cls == Lenses.class) {\n"
        "      Lenses l = new Lenses();\n"
        "      current = l;\n"
        "      currentPage = \"Lenses\";\n"
        "      l.onCreate(null);\n"
        "    } else {\n"
        "      throw new IllegalStateException(\"Unknown Activity: \" + cls);\n"
        "    }\n"
        "  }\n"
        "  static void handlePendingNav() {\n"
        "    if (current.pendingStart != null) {\n"
        "      Intent intent = current.pendingStart;\n"
        "      current.pendingStart = null;\n"
        "      if (intent.targetClass != null) {\n"
        "        current.dispatchPause();\n"
        "        launch(intent.targetClass);\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "  static void emitSnapshot() {\n"
        "    StringBuilder sb = new StringBuilder();\n"
        "    sb.append(\"SNAP|\").append(currentPage);\n"
        "    if (current instanceof anDOF) {\n"
        "      for (Map.Entry<String, String> e : MENU_TITLES.entrySet()) {\n"
        "        sb.append(\"|T:\").append(e.getKey()).append(\"=\").append(toB64(e.getValue()));\n"
        "      }\n"
        "      for (Map.Entry<String, View> e : current.namedViews.entrySet()) {\n"
        "        if (e.getValue() instanceof TextView) {\n"
        "          sb.append(\"|T:\").append(e.getKey()).append(\"=\").append(toB64(((TextView) e.getValue()).getTextString()));\n"
        "        } else if (e.getValue() instanceof SeekBar) {\n"
        "          SeekBar sk = (SeekBar) e.getValue();\n"
        "          sb.append(\"|V:\").append(e.getKey()).append(\"=\").append(sk.getVisibility() == View.VISIBLE ? \"1\" : \"0\");\n"
        "          sb.append(\"|S:\").append(e.getKey()).append(\"=\").append(sk.getProgress()).append(\"/\").append(sk.getMax());\n"
        "        }\n"
        "      }\n"
        "    } else if (current instanceof Settings) {\n"
        f"      sb.append(\"|T:activity_title=\").append(toB64(fromB64(\"{b64(activity_labels['Settings'])}\")));\n"
        "    } else if (current instanceof Lenses) {\n"
        f"      sb.append(\"|T:activity_title=\").append(toB64(fromB64(\"{b64(activity_labels['Lenses'])}\")));\n"
        "    }\n"
        "    System.out.println(sb.toString());\n"
        "  }\n"
        "  public static void main(String[] args) throws Exception {\n"
        "    Locale.setDefault(Locale.US);\n"
        + "\n".join(str_init_lines) + "\n"
        + "\n".join(menu_id_lines) + "\n"
        "    Scanner sc = new Scanner(System.in, StandardCharsets.UTF_8);\n"
        "    while (sc.hasNextLine()) {\n"
        "      String line = sc.nextLine().trim();\n"
        "      if (line.isEmpty()) continue;\n"
        "      String[] parts = line.split(\"\\\\|\");\n"
        "      String op = parts[0];\n"
        "      if (op.equals(\"START\")) {\n"
        "        Context.PREF_STORES.clear();\n"
        "        anDOF.myData = null;\n"
        "        Toast.LAST_TOAST = null;\n"
        "        launch(anDOF.class);\n"
        "        emitSnapshot();\n"
        "      } else if (op.equals(\"CLICK\")) {\n"
        "        String id = parts[1];\n"
        "        Integer mid = MENU_IDS.get(id);\n"
        "        if (mid == null) throw new IllegalStateException(\"Unknown menu id: \" + id);\n"
        "        current.onOptionsItemSelected(new MenuItem(mid));\n"
        "        handlePendingNav();\n"
        "        emitSnapshot();\n"
        "      } else if (op.equals(\"SEEK\")) {\n"
        "        SeekBar sb = (SeekBar) current.namedViews.get(parts[1]);\n"
        "        sb.seekFromUser(Integer.parseInt(parts[2]));\n"
        "        emitSnapshot();\n"
        "      } else if (op.equals(\"LIST_CLICK\")) {\n"
        "        ListActivity la = (ListActivity) current;\n"
        "        la.getListView().clickItem(Integer.parseInt(parts[2]));\n"
        "        handlePendingNav();\n"
        "        emitSnapshot();\n"
        "      } else if (op.equals(\"BACK\")) {\n"
        "        current.onKeyDown(4, new KeyEvent());\n"
        "        handlePendingNav();\n"
        "        emitSnapshot();\n"
        "      } else if (op.equals(\"PAUSE\")) {\n"
        "        current.dispatchPause();\n"
        "        emitSnapshot();\n"
        "      } else if (op.equals(\"RESTART\")) {\n"
        "        anDOF.myData = null;\n"
        "        launch(anDOF.class);\n"
        "        emitSnapshot();\n"
        "      } else {\n"
        "        throw new IllegalStateException(\"Unknown op: \" + op);\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "}\n"
    )
    (src / "Harness.java").write_text(harness, encoding="utf-8")

    javac = shutil.which("javac")
    java = shutil.which("java")
    if not javac or not java:
        raise RuntimeError("JDK javac/java not found in PATH")

    java_sources = sorted(src.rglob("*.java"))
    run([javac, "-encoding", "UTF-8", "-d", classes, *java_sources])

    trace_defs = [
        ("default_and_sliders_boundary", [
            {"type": "start"},
            {"type": "seek", "target": "aperture_seek", "value": 6},
            {"type": "seek", "target": "focal_seek", "value": 10},
            {"type": "seek", "target": "distance_seek", "value": 45},
            {"type": "seek", "target": "distance_seek", "value": 0},
            {"type": "seek", "target": "focal_seek", "value": 0},
            {"type": "seek", "target": "aperture_seek", "value": 18},
        ]),
        ("camera_settings_roundtrip", [
            {"type": "start"},
            {"type": "click", "target": "settings"},
            {"type": "list_click", "target": "list", "index": 2},
            {"type": "click", "target": "settings"},
            {"type": "list_click", "target": "list", "index": 15},
            {"type": "click", "target": "settings"},
            {"type": "back"},
        ]),
        ("lens_selection_prime_and_zoom", [
            {"type": "start"},
            {"type": "click", "target": "lenses"},
            {"type": "list_click", "target": "list", "index": 7},
            {"type": "seek", "target": "aperture_seek", "value": 6},
            {"type": "click", "target": "lenses"},
            {"type": "back"},
            {"type": "click", "target": "lenses"},
            {"type": "list_click", "target": "list", "index": 11},
            {"type": "seek", "target": "distance_seek", "value": 15},
        ]),
        ("cross_page_persistence_cold_restart", [
            {"type": "start"},
            {"type": "click", "target": "settings"},
            {"type": "list_click", "target": "list", "index": 12},
            {"type": "click", "target": "lenses"},
            {"type": "list_click", "target": "list", "index": 0},
            {"type": "seek", "target": "focal_seek", "value": 8},
            {"type": "seek", "target": "aperture_seek", "value": 9},
            {"type": "seek", "target": "distance_seek", "value": 10},
            {"type": "pause"},
            {"type": "restart"},
            {"type": "click", "target": "settings"},
            {"type": "list_click", "target": "list", "index": 15},
            {"type": "pause"},
            {"type": "restart"},
        ]),
        ("prime_lens_persistence_restart", [
            {"type": "start"},
            {"type": "click", "target": "lenses"},
            {"type": "list_click", "target": "list", "index": 5},
            {"type": "seek", "target": "distance_seek", "value": 30},
            {"type": "pause"},
            {"type": "restart"},
        ]),
    ]

    oracle_traces = []
    for name, actions in trace_defs:
        lines = []
        for act in actions:
            t = act["type"]
            if t == "start":
                lines.append("START")
            elif t == "click":
                lines.append(f"CLICK|{act['target']}")
            elif t == "seek":
                lines.append(f"SEEK|{act['target']}|{act['value']}")
            elif t == "list_click":
                lines.append(f"LIST_CLICK|{act['target']}|{act['index']}")
            elif t == "back":
                lines.append("BACK")
            elif t == "pause":
                lines.append("PAUSE")
            elif t == "restart":
                lines.append("RESTART")
        stdout = run([java, "-cp", classes, "Harness"], stdin="\n".join(lines) + "\n")
        snaps = [l for l in stdout.splitlines() if l.startswith("SNAP|")]
        if len(snaps) != len(actions):
            raise RuntimeError(f"Snapshot count mismatch for {name}: {len(snaps)} != {len(actions)}")
        steps = []
        for act, raw in zip(actions, snaps):
            parts = raw.split("|")
            page = parts[1]
            text_map = {}
            vis_map = {}
            for tok in parts[2:]:
                kind, kv = tok.split(":", 1)
                k, v = kv.split("=", 1)
                if kind == "T":
                    text_map[k] = base64.b64decode(v).decode("utf-8")
                elif kind == "V":
                    vis_map[k] = (v == "1")
            step_obj = {"action": act, "page": page, "text": text_map}
            if vis_map:
                step_obj["visible"] = vis_map
            steps.append(step_obj)
        oracle_traces.append({"name": name, "steps": steps})

    oracle = {
        "schema_version": "1.0",
        "case_name": "andof_13",
        "source_apk_sha256": EXPECTED_APK_SHA256,
        "oracle_kind": "independent_jdk21_apk_jadx_reference",
        "locale": "en-US",
        "note": "Generated directly from unmodified org.quovadit.apps.andof_9.apk JADX --no-debug-info sources in JDK 21 against narrow Android stubs; never generated from HongQian IR.",
        "traces": oracle_traces,
    }
    (out / "ui-oracle.json").write_text(json.dumps(oracle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.write_frozen:
        frozen = Path(__file__).resolve().parent / "ui-oracle.json"
        frozen.write_text(json.dumps(oracle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(oracle_traces)} traces / {sum(len(t['steps']) for t in oracle_traces)} snapshots.")


if __name__ == "__main__":
    main()
