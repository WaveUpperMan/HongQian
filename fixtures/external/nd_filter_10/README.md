# ND Filter 1.0 原始 APK 本地存储迁移与验证案例

这是 Nebojsa Ciric 在 Apache-2.0 许可下公开发布的中灰滤镜快门计算器，由 F-Droid Archive 签名分发；不是鸿迁自建样例，也不是盲测。

- 原始 APK：`org.kaziprst.android.ndfilter_1.apk`（54,429 字节）
- 上游来源：
  - F-Droid Archive APK：`https://f-droid.org/archive/org.kaziprst.android.ndfilter_1.apk`
  - F-Droid 源码归档：`https://f-droid.org/archive/org.kaziprst.android.ndfilter_1_src.tar.gz`
  - 上游 GitHub 仓库：`https://github.com/nciric/NDFilter`（含 `LICENSE.md` 的 v1.0 提交 `026ad9b561b95b2773ab3a699c9a3f62144d9ac8`）
- Manifest 信息：`package="org.kaziprst.android.ndfilter"`、`versionName="1.0"`、`versionCode="1"`、单 Activity `org.kaziprst.android.ndfilter.ShutterSpeedActivity`，无权限、无原生 `.so` 库、单 DEX。
- APK SHA-256：`741416710eef221e7ebfb07064ee876a810730eb71815bf7070ad106893a6bd0`（与 F-Droid Archive 索引哈希一致）。
- F-Droid 签名证书 SHA-256：`3df23a80f015d02268c56a3ce8c0e61ad064d5634cda623f02d4ceab9633b217`。
- 许可：Apache-2.0，原件见 `UPSTREAM-LICENSE.txt`（SHA-256 `47b3f8af497c63a097d97188fac5003028fc094759c9110a220e8493d34bdebf`）。第三方 APK 不进入本项目 Git。

## 本地持久化行为

应用在单页面中通过 `android.content.SharedPreferences`（store 名 `"Shared preferences"`，`MODE_PRIVATE` = `0`）持久化两个整型选择索引：

- 写入时机：`onPause()` 中调用 `getSharedPreferences("Shared preferences", 0).edit()`，写入 `SHUTTER_INDEX` 与 `ND_INDEX`，并调用 `commit()`。
- 读取时机：冷启动 `onCreate(Bundle)` 在 `savedInstanceState == null` 分支中调用 `getInt("SHUTTER_INDEX", 0)` 与 `getInt("ND_INDEX", 0)`，恢复两个 `NumberPicker` 的当前值并重新计算 `calculated_shutter_speed`。
- 同时包含 `onSaveInstanceState(Bundle)` 与 `savedInstanceState != null` 分支；鸿迁转换器完整解析并校验该分支，但显式发出 `INSTANCE_STATE_COLD_START_ONLY` 警告，仅对冷启动 `SharedPreferences` 持久化路径做重启读写验收，不声称验收 Android 配置变更/进程回收时的 `Bundle` 状态恢复。

## 独立行为预期来源

`ui-oracle.json` 冻结于实现转换器支持之前（修正 JADX 对 XML `\"` 的再转义后复冻，与 `aapt2 dump resources` 编译产物一致），SHA-256 为 `307c60121811701f5420e9ee0d3ac23314056c1a4c11a5049aaadfed9b8c6849`。

- 独立参考由 `build_reference.py` 对原始未修改 APK 的新 JADX 反编译 Java（`ShutterSpeedActivity.java`、`ShutterSpeedCalculator.java`、`R.java`）在 JDK 21（`-Duser.language=en -Duser.country=US`）配合窄 Android API 替身与跨重启持久化存储替身编译执行生成，不使用鸿迁 IR。
- 明确标注 `APK_JADX_SOURCE_RECOMPILED_JVM_WITH_NARROW_ANDROID_STUBS_LOCALE_US`；不是 Android 真机运行结果。
- 冻结 UI 轨迹共 7 组 / 55 个步骤快照，覆盖：
  1. 首次冷启动默认值、修改选择、`onPause` 保存、`force-stop` 后冷重启读回；
  2. 未经 `onPause` 直接强杀丢失未提交修改、再次修改并 `onPause` 覆盖保存后重启读回；
  3. 全部 5 类快门计算分支（分数秒、`1s`、一位小数秒、整数秒、整分钟、分+秒、时+分）；
  4. 将已保存的非零值重置回 `(0, 0)` 后 `onPause` 覆盖并重启读回。
- 另生成全部 `55 × 15 = 825` 组计算网格用于主机端全量比对。

## 复现命令（PowerShell）

在项目根目录使用已有工具链与 D 盘新英文目录：

```powershell
$caseDir = 'D:/HarmonyTools/evaluation/ndfilter-reproduce-01'
New-Item -ItemType Directory -Path $caseDir -ErrorAction Stop
$apkFile = "$caseDir/org.kaziprst.android.ndfilter_1.apk"
Invoke-WebRequest 'https://f-droid.org/archive/org.kaziprst.android.ndfilter_1.apk' -OutFile $apkFile
if ((Get-FileHash $apkFile -Algorithm SHA256).Hash.ToLowerInvariant() -ne '741416710eef221e7ebfb07064ee876a810730eb71815bf7070ad106893a6bd0') { throw 'APK hash mismatch' }
.\.venv\Scripts\python.exe scripts\verify_apk_case.py --apk $apkFile --oracle fixtures\external\nd_filter_10\ui-oracle.json --out "$caseDir/verification" --provenance external_release --expected-apk-sha256 741416710eef221e7ebfb07064ee876a810730eb71815bf7070ad106893a6bd0 --emulator
```

重建并核对独立 JVM 参考预期：

```powershell
java -cp tools\jadx\lib\jadx-1.5.6-all.jar jadx.cli.JadxCLI --no-debug-info --threads-count 2 -d "$caseDir/decoded" $apkFile
.\.venv\Scripts\python.exe fixtures\external\nd_filter_10\build_reference.py --decoded "$caseDir/decoded" --out "$caseDir/reference"
```

验收范围限制：仅限默认英文资源与竖屏布局（`layout-land` 与 `values-sr` 发出 `DEFAULT_RESOURCE_CONFIG_ONLY` 警告），小数格式化采用 US 点号小数（`LOCALE_US_DECIMAL_FORMAT` 警告），`NumberPicker` 映射为带 `-`/`+` 步进与当前文本显示的 ArkUI 组件（`COSMETIC_LAYOUT_ONLY` 警告）。不宣称物理真机、开发者签名或 Android/鸿蒙双端设备等价。
