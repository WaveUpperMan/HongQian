# Multi-page explicit Intent + SharedPreferences regression (`multipage_ledger`)

This is a self-authored HongQian regression fixture, not an external real-world
application or blind test. Java/XML sources are builder inputs and test oracles
only; the converter receives the resulting binary-resource/DEX APK.

It exercises:
- Two `android.app.Activity` screens (`MainActivity` launcher + `DetailActivity` `exported="false"`).
- Explicit `new Intent(this, DetailActivity.class)` with `putExtra` (`String`, `int`, `boolean`) and `startActivity(intent)`.
- Target page reading `getIntent().getStringExtra`, `getIntExtra`, `getBooleanExtra`.
- Returning via `finish()` (confirm & cancel) and system Back (`KEYCODE_BACK`), triggering caller `onResume()` (`onPageShow()`).
- Cross-page `SharedPreferences` persistence surviving `aa force-stop` + cold restart.
