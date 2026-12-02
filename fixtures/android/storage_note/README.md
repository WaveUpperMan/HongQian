# Local storage binary APK regression (`storage_note`)

This is a self-authored HongQian fixture, not an external application, independent
blind test, or device-execution result. Java/XML sources are builder inputs and
independent test oracles only; the converter receives the resulting binary-resource/DEX APK.

It exercises explicit save-on-click persistence across two isolated Android
`SharedPreferences` stores (`getSharedPreferences("hq_notes_store", MODE_PRIVATE)` and
`getPreferences(MODE_PRIVATE)`), covering `String`, `int`, and `boolean` values,
`apply()` and `commit()`, `remove()` and `clear()`, and reading values back after
cold restart (`force-stop` + `start`).

Rebuild into a new directory using the existing pinned tools and fixture-only key:

```powershell
.\.venv\Scripts\python.exe scripts\build_storage_fixture.py --out artifacts\storage-apk-new\build
$env:HONGQIAN_STORAGE_APK=(Resolve-Path artifacts\storage-apk-new\build\storage-note.apk).Path
.\.venv\Scripts\python.exe -m pytest -q tests\test_storage_apk.py
```
