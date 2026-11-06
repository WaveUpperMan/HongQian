# Power Calculator 原始 APK 验证案例

这是 Sumit Bisht 在 MIT 许可下公开的历史小应用，不是鸿迁自建样例，也不是盲测。
固定上游提交 `ed9ba713878dc1bf51d003e85a59b0991338e525`，
文件 `Releases/Calculator0.1.apk`；Manifest 实际 versionName=1.0、versionCode=1。
它是作者提交到仓库的原始 APK，并非 GitHub Release 附件；未由鸿迁重建或修改。

APK SHA-256：`b3314fd00af283b7a136fe4f3331e0dc895c2f54ef2b1f9c4f74740fa66d302f`。
来源和许可见 `case.json`、`UPSTREAM-LICENSE.txt`；第三方 APK 不进入本项目 Git。
不要用较新版本替换此输入后继续沿用本案例结论。

## 复现转换与验证

使用已有工具链，在项目根目录运行。每次更换输出目录；本机缓存/证据使用 D 盘。

```powershell
$caseDir = 'D:/HarmonyTools/evaluation/power-reproduce-01'
New-Item -ItemType Directory -Path $caseDir -ErrorAction Stop
$apkFile = "$caseDir/Calculator0.1.apk"
Invoke-WebRequest 'https://raw.githubusercontent.com/SumitBisht/Power-Calculator/ed9ba713878dc1bf51d003e85a59b0991338e525/Releases/Calculator0.1.apk' -OutFile $apkFile
if ((Get-FileHash $apkFile -Algorithm SHA256).Hash.ToLowerInvariant() -ne 'b3314fd00af283b7a136fe4f3331e0dc895c2f54ef2b1f9c4f74740fa66d302f') { throw 'APK hash mismatch' }
.venv/Scripts/python.exe scripts/verify_apk_case.py --apk $apkFile --oracle fixtures/external/power_calculator_01/ui-oracle.json --out "$caseDir/verification" --provenance external_release --expected-apk-sha256 b3314fd00af283b7a136fe4f3331e0dc895c2f54ef2b1f9c4f74740fa66d302f --emulator
```

不传 `--emulator` 时仅运行主机 IR 对照；`--build` 增加未签名 HAP 编译。
模拟器应先通过 HDC 连接到 `127.0.0.1:10001`，使用本机已有实例和已处理的输入法。
脚本在转换子进程结束后才读取预期文件，转换命令只接收 APK；这是输入接口隔离，
不是操作系统文件访问沙箱。分阶段实际结果在新目录 `summary.json`；
通用验证器目前不调用旧四样例专用的 `record-emulator`，不能把旧登记接口用于本案例。

## 预期从哪里来

`ui-oracle.json` 原样冻结于 2026-11-05，SHA-256 为
`6339a1dadcd5cb6493b22bb3ce6fffe9d9babdd976cd31e79be3140b0ab24e03`。
44 组操作共 264 个快照，每个快照检查全部 10 个文字/按钮/输入框值。
覆盖普通计费、小数、负结果、重复点击、空输入、除零、极长数字、精度和显示阈值。

预期独立执行 APK 新反编译的 Java，在 JDK 21 上配合窄 Android API 替身得到。
没有使用迁移 IR 计算预期，也没有找到与该历史 APK 匹配的上游原始 JVM 类；
因此明确标注 `APK_JADX_SOURCE_RECOMPILED_JVM_WITH_NARROW_ANDROID_STUBS`。
它不能证明 JADX 恢复完全准确，也不能替代 Android 设备执行。

可重新生成并与冻结预期逐快照比较：

```powershell
java -cp tools/jadx/lib/jadx-1.5.6-all.jar jadx.cli.JadxCLI --no-debug-info --threads-count 2 -d "$caseDir/decoded" $apkFile
.venv/Scripts/python.exe fixtures/external/power_calculator_01/build_reference.py --decoded "$caseDir/decoded" --out "$caseDir/reference"
```

重建器仅用于独立验证；应用专用名称不会进入转换器。它另外保存 30 组任意文本 API
探针，但这些会绕过原输入框的数字限制，不能算作 44 组 UI 域验证的一部分。
界面输入仅证明 ASCII 数字/空字符串的指定场景，未验收 Android 输入法、主题、像素布局、
完整生命周期、物理设备或跨平台设备等价。
