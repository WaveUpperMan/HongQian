# External Modern Game Case: Block'Buster 1.6 (Android 15 / API 35)

- **App**: Block'Buster 1.6 (`org.asafonov.blockbuster`, `versionCode=12`, `versionName="1.6"`, `minSdk=29`, `targetSdk=35`)
- **Category**: Playable offline HTML5 / Canvas Arkanoid brick-breaker game (non-calculator modern Android 15 release)
- **License**: MIT ([UPSTREAM-LICENSE.txt](UPSTREAM-LICENSE.txt), verbatim `LICENSE` from `https://github.com/asafonov/blockbuster.apk`)
- **Official Release APK (unmodified, NOT committed to Git)**: `https://f-droid.org/repo/org.asafonov.blockbuster_12.apk` (`194,037` bytes, SHA-256 `26d763ba7360fe0b4bde3e571b7bd92d8a2a05e695f5835e12421e38cfc204d1`)
- **APK Signature Verification**: `apksigner verify --verbose --print-certs` verified v1+v2+v3 signatures (`SHA-256 35d29b4e4393e3ddc7de17168da642177097529469396f9ef9d26ea7e620bfbd`, evidence in `artifacts/comprehensive-20261203/blockbuster-signature`).

## Migrated Capabilities

1. Static `android:screenOrientation="landscape"` → HarmonyOS `module.json5` `abilities[0].orientation = "landscape"`.
2. `android.webkit.WebView` + `WebSettings` (`setJavaScriptEnabled(true)`, `setDomStorageEnabled(true)`) + validated `BoundedWebViewClientHelper` (`MyWebViewClient`) + `onBackPressed()` (`canGoBack`/`goBack`/`super.onBackPressed`) → native HarmonyOS `@kit.ArkWeb` `Web({ src: $rawfile("index.html"), controller })` + `onBackPress()`.
3. All 9 offline assets (`index.html`, `main.js`, `style.css`, `Iceland-Regular.ttf`, `Play-Regular.ttf`, `skin/ico.png`, `sound/ball.mp3`, `sound/bonus.mp3`, `sound/explosion.mp3`) SHA-256 verified and packaged into `entry/src/main/resources/rawfile/`.

## Honest Scope Notes

- Explicit warning `WEBVIEW_EMBEDDED_RUNTIME` records that in-page HTML/CSS/JavaScript game logic executes inside HarmonyOS `@kit.ArkWeb` rather than the host Java IR interpreter.
- Fail-closed guards reject remote `http(s)://` URLs, `addJavascriptInterface`, `evaluateJavascript`, `SensorManager`, custom `shouldInterceptRequest`, missing local assets, or binary payloads inside `assets/`.
- Signing, physical HarmonyOS device behavior, and real Android device behavior are `not_run`.
