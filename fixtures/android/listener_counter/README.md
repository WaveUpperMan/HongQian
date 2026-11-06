# Anonymous listener binary APK regression

This is a self-authored HongQian fixture, not an external application, independent
blind test, or device-execution result. Java/XML sources are builder inputs and
test oracles only; the converter receives the resulting binary-resource/DEX APK.

The Activity registers two anonymous `View.OnClickListener` callbacks, captures a
startup-local `EditText`, and updates private outer Activity fields via
`MainActivity.this`. It intentionally retains the compiler's real private-field
access patterns instead of changing fields to public to bypass frontend limits.

Rebuild into a new directory using the existing pinned tools and fixture-only key:

```powershell
.\.venv\Scripts\python.exe scripts\build_listener_fixture.py --out artifacts\listener-apk-new\build
$env:HONGQIAN_LISTENER_APK=(Resolve-Path artifacts\listener-apk-new\build\listener-counter.apk).Path
.\.venv\Scripts\python.exe -m pytest -q tests\test_dynamic_apk.py
```

Each build records tool versions, source/tool/APK hashes and individual commands,
exit statuses and raw output. Existing output directories are rejected. APK,
classes and private fixture key stay in ignored local directories.

First 2026-11-05 APK build passed; the existing converter blocked because JADX
retained the compiler-generated `access$012` compound-assignment accessor.
The original APK and failed conversion are preserved under
`artifacts/listener-apk-20261105/build-first` and `convert-first`.
Subsequent conversion outcomes must be reported separately from this initial failure.
