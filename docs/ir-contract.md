# HongQian IR v0.1

The converter reads only the input APK and files freshly decoded from it. Fixture
sources are test oracles, never converter inputs. Missing semantics are blockers.

```json
{
  "schema_version": "0.1",
  "source": {"sha256": "...", "package_name": "org.example.counter", "activity": "org.example.counter.MainActivity"},
  "status": "supported",
  "ui": {"type": "column", "id": "root", "children": [
    {"type": "text", "id": "counter", "text": "0"},
    {"type": "button", "id": "add", "text": "Add", "on_click": "increment"}
  ]},
  "state": [{"name": "count", "type": "int", "initial": 0}],
  "on_start": [{"op": "set_text", "target": "counter", "expr": {"kind": "to_string", "expr": {"kind": "state", "name": "count"}}}],
  "handlers": [{"name": "increment", "operations": [
    {"op": "assign", "target": "count", "expr": {"kind": "binary", "operator": "+", "left": {"kind": "state", "name": "count"}, "right": {"kind": "literal", "value": 1}}},
    {"op": "set_text", "target": "counter", "expr": {"kind": "to_string", "expr": {"kind": "state", "name": "count"}}}
  ]}],
  "diagnostics": []
}
```

UI types: column, row, text, button, input, picker, slider, list, webview. IDs must be unique identifiers.
Both XML clicks and supported anonymous Button listeners normalize to `on_click`
and a handler. Listener callbacks are not executed during startup; captured widget
bindings must remain stable. Listener registration itself adds no state operation.
`NumberPicker` normalizes to `picker` with `min <= initial <= max`, optional
string `labels` (length `max - min + 1`), and optional `on_change` pointing to a
handler declaring `"param"` with `"param_type": "int"`. Picker auxiliary IDs
(`<id>_dec`, `<id>_inc`, `<id>_picker`) must not collide with layout IDs.
`SeekBar` normalizes to `slider` with `min = 0`, `max >= 0`, `initial` in `[0, max]`,
and optional `on_change` pointing to a handler declaring `"param"` (`"param_type": "int"`).
Slider auxiliary IDs (`<id>_dec`, `<id>_val`, `<id>_inc`, `<id>_slider`) must not collide
with layout IDs.
`ListView` / `ListActivity` (`@android:id/list`) normalizes to `list` with optional
`items` (initial string list), `selected` (optional int), and optional `on_item_click`
pointing to a handler declaring `"param"` (`"param_type": "int"`).
`ScrollView` flattens to a vertical container; static cosmetic `ImageView` nodes are
omitted with warning `COSMETIC_IMAGE_IGNORED`.
Options menus inflated from `res/menu/*.xml` in `onCreateOptionsMenu` with bounded
`onOptionsItemSelected` `switch (item.getItemId())` normalize to top-bar `button` widgets.
Input widgets have optional initial `text` and optional `hint`. Leaf widgets (`text`, `button`, `input`, `picker`, `slider`, `list`) support optional `enabled` (boolean, default `true`) and optional `visible` (`"visible"` | `"invisible"` | `"gone"`, default `"visible"`); `text`, `button`, `input` also support optional `initial_focus` (at most one per page), `on_text_changed` (zero-arg handler invoked synchronously on text updates), and `on_focus_change` (handler declaring `"param"` with `"param_type": "bool"` invoked synchronously on focus transitions). Only column/row have children.
State types: `int`, `string`, `bool`, and `string_set` (unique string set initialized to a list of strings, used for bounded `HashSet<TextView|String>` tracking). Pure helper expressions and functions additionally support signed Java int64 `long`, binary32 `float32` (`parse_float32` / `Math.fround`), and exact finite `decimal` (`BigDecimal`) semantics.
Optional top-level IR sections:
- `storage`: `[{"store": "<name>", "kind": "preferences"}]` (nonempty UTF-8
  store name <= 200 bytes without `/`, `\`, `..`, or NUL).
- `shared_state`: app-level mutable scalar fields (`int`, `string`, `bool`) owned by a
  validated bounded `StatefulModelHelper` singleton shared across Activities.
- `arrays`: `{"<name>": {"element_type": "int|double|string", "values": [...]}}`
  for validated static final 1D constant arrays in pure/stateful helper classes.
- `arrays2d`: `{"<name>": {"element_type": "int|double|string", "values": [[...], ...]}}`
  for validated static final 2D constant arrays in helper classes.
- `functions`: acyclic helper functions `[{"name", "params", "return_type", "operations",
  "allow_shared"?}]`. Pure static functions cannot access Activity state, widgets,
  shared state, or storage. `StatefulModelHelper` methods set `"allow_shared": true`
  (and may return `"void"` or `"string_array"`) to read/write `shared_state`, constant
  `arrays`/`arrays2d`, and validated `SharedPreferences`.
- `on_pause`: activity operations mapped from `Activity.onPause()`, emitted as
  ArkUI `onPageHide()` (and invoked synchronously via `hqRunPause()` before `replaceUrl`
  transitions so destination `aboutToAppear()` observes saved preferences).
- `on_resume`: activity operations mapped from `Activity.onResume()`, emitted as
  ArkUI `onPageShow()`.
- `on_back`: activity operations mapped from `Activity.onKeyDown(KEYCODE_BACK, ...)` or bounded `Activity.onBackPressed()` (`if (webView.canGoBack()) webView.goBack(); else super.onBackPressed();`), emitted as ArkUI `onBackPress()`.
- `orientation`: optional static screen orientation (`unspecified` | `portrait` | `landscape` | `auto_rotation_landscape` | `auto_rotation_portrait` | `auto_rotation`) mapped from `android:screenOrientation` into HarmonyOS `module.json5` `abilities[0].orientation`.
- `rawfile_assets`: optional SHA-256 inventory (`<= 500` files, `<= 50 MiB`, canonical relative paths with zero `.so`/`.dex`/`.apk`/`.jar` binaries) of verified APK `assets/` packaged into HarmonyOS `entry/src/main/resources/rawfile/` for bounded `webview` widgets (`@kit.ArkWeb` `Web($rawfile(...))`, emitting `WEBVIEW_EMBEDDED_RUNTIME`; remote URLs, `addJavascriptInterface`, and `evaluateJavascript` fail closed).
- `on_save_instance_state`: bounded scalar `Bundle.put*` entries recognized from
  `Activity.onSaveInstanceState(Bundle)` with explicit warning
  `INSTANCE_STATE_COLD_START_ONLY`.
- `entry_page` & `pages`: optional multi-page extension (`2..16` pages) when an
  APK declares multiple direct `android.app.Activity` subclasses with exactly one
  `MAIN`/`LAUNCHER` entry Activity. Each page entry owns its own `id`, `activity`,
  `ui`, `state`, `on_start`, optional `on_resume`/`on_pause`/`on_back`/`on_save_instance_state`,
  and `handlers`, while sharing app-level `storage`, `shared_state`, `arrays`, `arrays2d`,
  and `functions`. Non-entry Activities with `android:launchMode="singleInstance"` are
  accepted only when post-verified to have replace-only entry/exit (`finish_current: true`)
  and no `onNewIntent` (emitting `SINGLE_INSTANCE_SECONDARY_APPROXIMATED`); non-entry
  custom `DEFAULT` intent-filters emit `CUSTOM_INTENT_FILTER_IGNORED`.
  Codegen emits `pages/HqRuntime.ets`, `pages/Index.ets` (entry page), and
  `pages/Page_<id>.ets` (secondary pages) registered in `main_pages.json`.

Operations: assign(state), assign_shared(shared_state), set_text(widget),
set_enabled(widget, bool_expr), set_visibility(widget, visible|invisible|gone),
request_focus(widget), set_picker(picker), set_slider_max(slider, int_expr),
set_slider_value(slider, int_expr), set_list_items(list, string_array_expr),
set_list_selection(list, int_expr), toast(string_expr), open_url(url),
set_add(string_set, string_expr), set_remove(string_set, string_expr), set_clear(string_set),
local_decl(name, type, expr), local_assign(name, expr), call_void(function, args[]),
return(expr, helper functions only), return_void(void handlers/helpers),
pref_commit(store, edits[]), navigate(target, params[], finish_current?), finish,
web_load(target, asset), web_go_back_or_exit(target),
if(condition, then[], else[]), try(body[], catch[]).
`navigate` models explicit `new Intent(this, TargetActivity.class)` with typed
`putExtra(String, int|String|boolean)` and `startActivity(intent)`, mapped to
HarmonyOS `this.getUIContext().getRouter().pushUrl({ url, params })` (or
`replaceUrl({ url, params })` after synchronous `hqRunPause()` when `finish_current`
is `true`, fused from `startActivity(intent); finish();`) with type-tagged
parameter keys (`i:`, `s:`, `b:`). Implicit intents (other than bounded literal
`http(s)` `ACTION_VIEW` mapped to `open_url` with `EXTERNAL_VIEW_INTENT_UNVERIFIED`),
undeclared target Activities, unlaunched intents, `startActivityForResult`, and flags
must block. `finish` models `Activity.finish()`, mapped to
`this.getUIContext().getRouter().back()`.
`toast` models `Toast.makeText(..., msg, ...).show()` with warning
`TOAST_DISPLAY_APPROXIMATED`.
`pref_commit` models an atomic `SharedPreferences.Editor` transaction
(`clear`, `remove(key)`, `put(key, value_type, value)`) committed by `.commit()` or
`.apply()`. Uncommitted editor writes, non-zero preference modes, and dynamic
store names must block. On HarmonyOS, `pref_commit` maps each validated store
name via a deterministic ASCII prefix (`hq_pref_<sha256[:16]>`) to
`@kit.ArkData` `preferences.getPreferencesSync` + `putSync`/`deleteSync`/`clearSync`
+ `flushSync()`.
`try` models one unused `java.lang.Exception` catch,
without resources/finally; preceding successful effects remain after an error.
Expressions: literal(value int/finite-double/string/bool), long_literal(int64),
state(name), shared_state(name), local(name), input(id), widget_text(id),
picker_value(id), slider_max(id), slider_value(id),
array_get(array, index), array_len(array), array2d_get(array, row, col), array2d_len(array),
string_len(expr), string_is_empty(expr), string_eq(left, right),
set_is_empty(set), set_contains(set, expr), set_contains_all(set, other),
decimal_format(expr, min_fraction_digits, max_fraction_digits, grouping),
decimal_parse(expr, grouping), parse_double_general(expr), parse_float32(expr),
bd_from_double(expr), bd_op(+|-|*|/, left, right, precision 0|16),
bd_strip_zeros(expr), bd_to_double(expr), try_expr(try, catch),
call(function, args[]), cast(target_type, expr), ternary(condition, then, else),
format_fixed(decimals 0..6, expr), pref_get(store, key, value_type, default),
has_saved_state, saved_state_get(key, value_type, default),
intent_extra(key, value_type, default),
binary(operator + - * / % == != < <= > >= && ||, left, right),
unary(operator - !, operand), to_string(expr), parse_int(expr), parse_double(expr).
`intent_extra` models `getIntent().getStringExtra(k)` (default `""` with warning
`INTENT_STRING_EXTRA_EMPTY_DEFAULT`), `getIntExtra(k, def)`, and `getBooleanExtra(k, def)`,
read via `HqRouteHelper` from `this.getUIContext().getRouter().getParams()`.
String concatenation uses operator + when either operand is string.
`input(id)` is the current input widget string, not its initial value.
`set_text` evaluates its expression once and updates that widget's stored string.
`set_picker` clamps to `[min, max]` without invoking `on_change`.
`if` keys are condition, then, else. Unknown forms must raise a blocker.
`parse_double` requires a direct input whose widget declares `input_filter:
"digits"`; arbitrary string expressions must block. Only ASCII digits and empty
input are in this domain. Empty input throws; long digit strings may overflow to
infinity. This does not implement the full Java `Double.parseDouble` grammar.
The frontend rejects signed/decimal input modes instead of silently dropping them.
Double arithmetic uses binary64, including NaN/infinity/signed zero; converting a
double to text follows the bounded JDK 21 reference checks. `format_fixed`
models bounded `String.format("%.Nf", double)` (`N` in `0..6`) under dot-decimal
US formatting (`LOCALE_US_DECIMAL_FORMAT` warning). Narrowing `(int)`/`(long)`
casts follow JLS §5.1.3 clamping/truncation. This is tested, not a
proof for every Android runtime or every binary64 value. State fields stay int/string/bool.
An input action replaces the widget text; digits controls filter non-ASCII digits.
Native UI input/IME edit sequences outside the tested domain are not proved equivalent.

TableLayout/TableRow, RelativeLayout, ScrollView, and GridLayout (grouping children by
`layout_row`/`layout_column` and skipping cosmetic `Space` and static `ImageView` nodes)
normalize to column/row without spanning or relative positioning. Sizes, themes, margins,
positioning and padding are approximate and receive a cosmetic-fidelity warning
(`COSMETIC_LAYOUT_ONLY`); ignored static `ImageView` nodes receive `COSMETIC_IMAGE_IGNORED`.
Alternate resource qualifiers (such as `layout-land` or non-default locale `values-*`)
receive `DEFAULT_RESOURCE_CONFIG_ONLY`.
Empty no-op `onCreateOptionsMenu(Menu)` returning a boolean literal receives
`EMPTY_OPTIONS_MENU_IGNORED`; bounded `MenuInflater.inflate(R.menu.*, menu)` paired with
`onOptionsItemSelected` `switch (item.getItemId())` normalizes to top-bar `button` widgets
(dynamic/unsupported menu operations still block). `ListView.setTextFilterEnabled(true)`
emits `LIST_TEXT_FILTER_IGNORED`.
Activity `implements View.OnClickListener` binds `this` only during startup;
the callback parameter must be unused. Private zero-argument or single-widget
void helpers (and JADX-promoted public helpers proven to be called from an
anonymous/inner listener of the same Activity, excluding lifecycle overrides)
are expanded with recursion/depth checks. Constant-only `BuildConfig.java`,
same-package stateless static helper classes (`PureStaticHelper`), immutable
value helper classes (`PureValueHelper`: `private final` fields initialized
1-to-1 in a single constructor, pure deterministic `BigDecimal` methods, optional
pure `toString()`), and bounded shared stateful model classes (`StatefulModelHelper`:
`()`/`(Context)` constructor, mutable scalar fields, 1D/2D constant literal arrays,
unique-store `SharedPreferences`, all methods pre-validated up front) are accepted
only when referenced by Activities; unreferenced helper classes block. A scalar
private-field compiler bridge is accepted only after proving its whole
signature/body and discarded-return call; the name or synthetic comment is never
evidence of its meaning.

No Java float fields, SQLite, arbitrary file I/O, null, reflection, native code,
network, background services, custom views, multidex or platform permissions are supported.

Diagnostic format: {severity: error|warning|info, code, message, location?}.
Warnings may concern cosmetic attributes only; unknown behavior is an error.
`status` is blocked if there is any error. A blocked IR must never emit a project.

Python module interfaces:

- frontend.analyze_apk(apk_path, jadx_path=None, work_dir=None) -> dict
- codegen.generate_project(ir, output_dir, sdk_version='6.0.0(20)', source_apk=None) -> Path
- codegen.render_page(ir) -> str
- semantics.run_trace(ir, actions) -> dict for portable, explicitly non-device tests
- inspection.inspect_apk(apk_path, deep=False, compute_hash=True) -> dict (streaming AXML/MultiDEX/ELF binary inspection when `deep=True`)
- hybrid.convert_hybrid(apk_path, output_dir, sdk_version='6.0.0(20)', jadx=None, compute_hash=True) -> dict (GB-scale layered Stage-Model ArkUI + NDK scaffold; never reports `strict_equivalence_verified: true`)

Codegen must validate identifiers and supported operations before generating text.
The CLI must refuse overwriting nonempty output directories by default.
Generated projects and reports must clearly state whether HarmonyOS compilation,
signing, installation and device behavior tests actually ran.

Report stages are outside the migration IR schema. `installation` may explicitly
be `passed_emulator_unsigned`; `harmony_emulator_behavior` records emulator-only
observations. `harmony_device_behavior` remains the physical-device stage.
An emulator result does not establish signing, Android-device execution or
cross-device comparison. Recording must bind the current build and HAP hash;
rebuilding clears the current emulator result while preserving historical files.
