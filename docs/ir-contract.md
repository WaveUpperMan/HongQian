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

UI types: column, row, text, button, input. IDs must be unique identifiers.
Both XML clicks and supported anonymous Button listeners normalize to `on_click`
and a handler. Listener callbacks are not executed during startup; captured widget
bindings must remain stable. Listener registration itself adds no state operation.
Input widgets have optional initial `text`. Only column/row have children.
State types: int, string. Integers follow signed Java int32 semantics.
Operations: assign(state), set_text(widget), if(condition, then[], else[]),
try(body[], catch[]). The latter models one unused `java.lang.Exception` catch,
without resources/finally; preceding successful effects remain after an error.
Expressions: literal(value int/finite-double/string/bool), state(name), input(id),
binary(operator + - * / % == != < <= > >= && ||, left, right),
unary(operator - !, operand), to_string(expr), parse_int(expr), parse_double(expr).
String concatenation uses operator + when either operand is string.
`input(id)` is the current input widget string, not its initial value.
`set_text` evaluates its expression once and updates that widget's stored string.
`if` keys are condition, then, else. Unknown forms must raise a blocker.
`parse_double` requires a direct input whose widget declares `input_filter:
"digits"`; arbitrary string expressions must block. Only ASCII digits and empty
input are in this domain. Empty input throws; long digit strings may overflow to
infinity. This does not implement the full Java `Double.parseDouble` grammar.
The frontend rejects signed/decimal input modes instead of silently dropping them.
Double arithmetic uses binary64, including NaN/infinity/signed zero; converting a
double to text follows the bounded JDK 21 reference checks. This is tested, not a
proof for every Android runtime or every binary64 value. State fields stay int/string.
An input action replaces the widget text; digits controls filter non-ASCII digits.
Native UI input/IME edit sequences outside the tested domain are not proved equivalent.

TableLayout/TableRow normalize to column/row without spanning. Table column sizes,
themes and padding are approximate and receive a cosmetic-fidelity warning.
Activity `implements View.OnClickListener` binds `this` only during startup;
the callback parameter must be unused. Private zero-argument void helpers are
expanded with recursion/depth checks. A scalar private-field compiler bridge is
accepted only after proving its whole signature/body and discarded-return call;
the name or synthetic comment is never evidence of its meaning.

No Java float/long fields, null, reflection, native code, network, background
services, custom views, multidex or platform permissions are supported.

Diagnostic format: {severity: error|warning|info, code, message, location?}.
Warnings may concern cosmetic attributes only; unknown behavior is an error.
`status` is blocked if there is any error. A blocked IR must never emit a project.

Python module interfaces:

- frontend.analyze_apk(apk_path, jadx_path=None, work_dir=None) -> dict
- codegen.generate_project(ir, output_dir, sdk_version='6.0.0(20)') -> Path
- codegen.render_page(ir) -> str
- semantics.run_trace(ir, actions) -> dict for portable, explicitly non-device tests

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
