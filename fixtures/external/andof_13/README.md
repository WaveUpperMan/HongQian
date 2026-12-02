# External Multi-Activity Case: anDOF 1.3

- **App**: anDOF 1.3 (`org.quovadit.apps.andof`, `versionCode=9`, `versionName="1.3"`)
- **Activities (3)**: `org.quovadit.apps.andof.anDOF` (entry), `org.quovadit.apps.andof.Settings` (`ListActivity`, 704 cameras), `org.quovadit.apps.andof.Lenses` (`ListActivity`, 41 lenses)
- **License**: GPL-3.0-only ([UPSTREAM-LICENSE.txt](UPSTREAM-LICENSE.txt), verbatim `COPYING.txt` from upstream tag `v1.3`)
- **Upstream Repository**: `https://sourceforge.net/p/andof/code` (git: `https://git.code.sf.net/p/andof/code`, tag `v1.3` -> commit `38cd5239415f8dd7ba36532a9f5ae644ef4aac50`)
- **Official Release APK (unmodified, NOT committed to Git)**: `https://f-droid.org/archive/org.quovadit.apps.andof_9.apk` (`264,983` bytes, SHA-256 `aaff2698bb6b5afb4ceafa7610b75425a3892ac5cb6dcdf7a9490d43d5dec91b`)
- **APK Signature Verification**: `apksigner verify --verbose --print-certs` verified v1 JAR signature (`CN=FDroid`, SHA-256 `20c9379d78a0785f0a0d57777a2e52ba14f84f98476125d284888fe16d55d894`, evidence in `artifacts/ext4-mp-20261203/andof-signature`).

## Independent Oracle Boundary

`build_reference.py` compiles the freshly JADX-decompiled `anDOF.java`, `Settings.java`, `Lenses.java`, `Data.java`, and `R.java` directly from the unmodified `org.quovadit.apps.andof_9.apk` in JDK 21 (`Locale.US`) against narrow Android API stubs — never using HongQian IR or ArkTS codegen — to freeze `ui-oracle.json` (`schema_version: "1.0"`, 5 multi-page traces / 43 snapshots).

## Honest Scope Notes

- All 3 Activities, Options Menu navigation (`Camera`, `Lens`), `SeekBar` updates, `ListActivity` selections (including scrolled rows), prime-lens `mFocalSeekBar.setVisibility(4)` hiding, `onKeyDown(KEYCODE_BACK)`, and `SharedPreferences("andof")` cold-restart persistence are verified on host and local HarmonyOS emulator.
- The `Help` menu item's external browser `Intent(ACTION_VIEW, http://andof.quovadit.org)` is mapped to HarmonyOS `ohos.want.action.viewData` with an explicit diagnostic (`EXTERNAL_VIEW_INTENT_UNVERIFIED`) and is not exercised against a live external browser during closed-world emulator verification.
- The decorative `ImageView` (`@drawable/sharp_area`) is flagged with `COSMETIC_IMAGE_IGNORED`; `Toast` is approximated via `promptAction.showToast` (`TOAST_DISPLAY_APPROXIMATED`); Android `singleInstance` secondary launchMode is mapped to single-instance replacement (`SINGLE_INSTANCE_SECONDARY_APPROXIMATED`).
- Signing, physical HarmonyOS device behavior, and real Android device behavior are `not_run`.
