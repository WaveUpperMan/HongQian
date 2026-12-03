# 鸿迁 HongQian

**APK 输入的双模式 Android → 原生鸿蒙（ArkTS/ArkUI/NDK）迁移与验证平台。**

本项目用于2026年操作系统设计赛华东区域赛鸿蒙专项。输入仅为 APK，转换器不读取原始 Android 工程，也不根据包名套人工重写模板：
- **严格等价模式（`--mode strict`，默认）**：针对受限 Java View / 多页面 / 本地存储 / 本地离线 WebView 子集做确定性转换，未知用法一律失闭（fail-closed）阻塞，并支持宿主机与鸿蒙模拟器闭环验证。
- **全面分层模式（`inspect --deep` / `convert --mode hybrid`）**：面向 **2 GB+ 商业包、MultiDEX、AndroidX/Kotlin 与 JNI `.so` 原生库**，流式解码二进制 AXML 清单、MultiDEX 类/SDK/API 映射与 ELF32/ELF64 原生依赖矩阵，生成可编译的鸿蒙 Stage-Model ArkUI 多页导航看板 + NDK `CMakeLists.txt` / C++ 桥接脚手架（显式标注 `migration_mode: "hybrid_scaffold"`、`strict_equivalence_verified: false`，绝不将脚手架冒充等价移植）。

## 在本机打开迁移操作台

在已配置的 Windows 工作区双击 [启动鸿迁操作台.cmd](启动鸿迁操作台.cmd)，浏览器会打开本机页面。也可以运行 `.venv/Scripts/python.exe scripts/workbench.py`。队员首次配置可参阅[工具链说明](docs/toolchain.md)。

1. 选择 **严格等价模式 (Strict)** 或 **全面分层模式 (Hybrid)**；浏览器直传支持 ≤100 MiB 的 APK，**2 GB+ 商业大包** 可通过下方“本机大包直接导入”输入本机路径直接流式分析（不拷贝原包）。
2. 生成成功后可下载完整鸿蒙工程（及分层审计报告 `MIGRATION_AUDIT.md` / `migration-audit.json`），也可点“构建 HAP”。构建使用本次生成的工程压缩包，并核对输入和输出的 SHA-256。
3. 启动已配置的本地模拟器，连接 HDC 后点“在模拟器启动”。安装和启动分别记录，确认目标应用窗口可见后才显示截图。行为用例另由案例验证器执行。

默认地址为 `http://127.0.0.1:8766/`，当前机器的历史记录保存在 `D:/HarmonyTools/workbench/runs`。同一份 APK 每次导入都有独立目录，刷新页面或重开操作台可继续查看。修改监听端口、记录目录或模拟器目标可用 `--port`、`--runs`、`--target`。若提示设备未连接，可运行 `& 'D:/HarmonyTools/DevEco Studio/sdk/default/openharmony/toolchains/hdc.exe' tconn 127.0.0.1:10001` 后重试。

## 目前实际完成的部分

- 构建真实 APK：二进制 AndroidManifest/XML 资源、DEX、测试签名。
- APK → JADX 临时反编译结果 → Java AST → 类型化中间表示。
- 恢复基础界面、XML 点击事件、受限匿名按钮监听器、int32 计算、输入/文字更新。
- 从中间表示生成 ArkTS/ArkUI 工程和逐阶段迁移报告。
- 对 Service、JNI、多 DEX、未知业务语句等明确阻塞。
- 提供主机端语义测试和独立 Java 字节码 / 生成逻辑对照。
- 使用实际 DevEco/HarmonyOS SDK 构建未签名 HAP，保留独立构建证据。
- 四个自建正例在本地鸿蒙模拟器免签安装并通过17个界面状态检查。
- 两份独立AI封存APK首次均阻塞；修复通用内联控件接收者后，80个主机/80个模拟器状态检查通过。
- `inspect`提供DEX、JNI/ABI和ZIP结构体检；工作日志、源码版本及证据包均可复查。

2026-11-06 已完成首个真实外部开源APK的受限主要功能案例：
**Power Calculator 原始APK → 原生HAP → 鸿蒙模拟器，44组/264个界面状态通过。**
独立预期来自APK反编译Java的JVM重编译，不是Android设备对照。
另有真实 DEX 匿名监听器自建回归 7 步通过。11月6日版本通过284项测试；11月11日操作台版本通过本地及 Windows CI 各294项测试，另有7组主机对照通过。结果见[操作台 CI 回执](records/2026-11-11/workbench-ci.json)。
来源、失败与验收边界见[本轮验证](docs/verification-20261106.md)，
复现入口见[真实案例](fixtures/external/power_calculator_01/README.md)。

2026-12-02 至 12-03 已完成单页面受限本地存储（`SharedPreferences` → `@kit.ArkData` `preferences`）迁移、多页面显式 `Intent` 导航、响应式表单与高精度小数、以及 `SeekBar`/`ListActivity`/`OptionsMenu`/共享状态模型扩展，累计打通 **4 个真实外部开源 APK**（含首个外部真实多页面 3-Activity 应用）的端到端鸿蒙模拟器行为验收与新一轮本地浏览器操作台验收：
- **真实外部开源 APK #2 — ND Filter 1.0**（F-Droid Archive，Apache-2.0）：原始 APK → 原生未签名 HAP → OpenHarmony 7.0.0.105 模拟器，**7 组 / 55 个界面状态（含 12 次切后台 `onPause`/`onPageHide` 与 13 次 `aa force-stop` 冷重启读回）通过**，主机端另验证全部 `55 × 15 = 825` 组计算网格 0 差异。
- **真实外部开源 APK #3 — Rule of Three 1.0.1**（F-Droid Archive，Apache-2.0，`de.steinpfeffer.rdt_1.apk`）：覆盖 `GridLayout`/`Space`/`<requestFocus/>`、动态 `setEnabled`、`TextWatcher` 单位镜像与脏状态集合、`View.OnFocusChangeListener` 焦点格式化、US `DecimalFormat` 与不可变 `BigDecimal`/`MathContext.DECIMAL64` 辅助类；原始 APK → 原生未签名 HAP → OpenHarmony 7.0.0.105 模拟器，**5 组 / 43 个界面状态及 602 次控件 `enabled` 断言全部通过**（407 条 HDC 命令）。
- **真实外部开源 APK #4（首个外部多页面 3-Activity 案例）— anDOF 1.3**（F-Droid Archive，GPL-3.0-only，`org.quovadit.apps.andof_9.apk`）：覆盖 3 个真实 Activity（`anDOF` / `Settings` 704 款相机列表 / `Lenses` 41 款镜头列表）、`SeekBar`、`ListActivity`/`ListView`、`res/menu/*.xml` 选项菜单、`onKeyDown(KEYCODE_BACK)` → `onBackPress()`、定焦镜头 `View.setVisibility` 动态显隐、`Toast`、共享有状态模型 `StatefulModelHelper` 与 `SharedPreferences("andof")` 跨页持久化；原始 APK → 原生未签名 HAP → OpenHarmony 7.0.0.105 模拟器，**5 组多页面轨迹 / 43 个界面状态、340 次文本断言、90 次可见性断言（含 6 次定焦隐藏）、3 次 `aa force-stop` 冷重启读回全部通过**（334 条 HDC 命令，43 份布局与 43 张 PNG 独立审计通过）。
- **真实外部开源 APK #5（现代 Android 15 非计算器可玩游戏）— Block'Buster 1.6**（F-Droid Main，MIT，`org.asafonov.blockbuster_12.apk`，`targetSdk=35`）：通用实现受限本地离线 `WebView` + `assets/` → HarmonyOS `@kit.ArkWeb` `Web($rawfile(...))` + `resources/rawfile/` + `BoundedWebViewClientHelper` + `onBackPressed()` + 静态 `android:screenOrientation="landscape"` 映射（失闭拒绝远程 URL、`addJavascriptInterface`、`evaluateJavascript`、未引用 Client 与非法载荷）；原始 APK → 原生未签名 HAP（`336,184` 字节，SHA-256 `8ec1df67...`，含 9 份 SHA-256 校验通过的 HTML/JS/CSS/TTF/PNG/MP3 游戏资源）→ OpenHarmony 7.0.0.105 模拟器 **横屏（`2232×1320`）实测可玩打砖块对局通过**（`Score: 56` → `New High Score: 58`，DOM Storage 写入与系统返回键退出实测验证）。
- **2.06 GB 商业 3D 音游全面分层迁移实测 — Arcaea 7.3.1c**（`moe.low.arc`，2.06 GB，MultiDEX + 16 个 C++ `.so`）：经 `inspect --deep` 流式解析出 12 Activity / 12 Service / 5 Receiver / 4 Provider / 20 权限 / 2 DEX 16,175 类（43 业务类 vs 14,405 第三方库类）/ 16 `.so` / 122 `Java_*` JNI 钩子 / 4 原生引擎（Cocos2d-x、FMOD、Crashlytics、DataStore）；经 `convert --mode hybrid` 生成 12 页 Stage-Model ArkUI 审计看板 + NDK `CMakeLists.txt` / C++ 桥接脚手架（显式声明 `migration_mode: "hybrid_scaffold"`、`strict_equivalence_verified: false`），经真实 Hvigor 6.26.9 编译出未签名 HAP（`140,288` 字节，SHA-256 `bf9c2858...`），并在 OpenHarmony 7.0.0.105 模拟器实测安装、启动、Overview/NDK/Routes Tab 切换与 `Page_FacebookActivity` 次级路由跳转。
- **自建回归夹具（单列，不计入外部应用）**：`storage-note.apk`（本地存储 1 组 / 11 界面状态、4 次冷重启）与 `multipage-ledger.apk`（两页显式 `Intent` 传参 + `finish()`/`KEYCODE_BACK` + `onResume`/`onPageShow` + 跨页持久化，1 组 / 15 界面状态、2 次冷重启）均通过真实模拟器验收。
- **本地浏览器操作台实测**：支持 `Strict` / `Hybrid` 双模式切换与 `/api/runs/local` 本机大包路径导入（突破 100 MiB 上传限制）；此前在 `http://127.0.0.1:8767/` 实测导入 **ND Filter 1.0**、**Rule of Three 1.0.1** 与 **multipage-ledger.apk** 全部通过预检、中文诊断、下载哈希校验与模拟器可见窗口启动。
- 最新全套本地测试 **370 项通过**（启用全部 3 份自建真实 DEX 回归 APK），原 7 组主机对照继续通过。来源、冻结预期、失败记录与复现命令见[ND Filter 1.0 案例说明](fixtures/external/nd_filter_10/README.md)、[Rule of Three 1.0.1 案例说明](fixtures/external/rule_of_three_101/README.md)、[anDOF 1.3 多页面案例说明](fixtures/external/andof_13/README.md)、[Block'Buster 1.6 游戏案例说明](fixtures/external/blockbuster_16/README.md)、[12月3日综合升级日志](records/2026-12-03/comprehensive-work-log.md)、[综合证据索引](records/2026-12-03/comprehensive-evidence-index.json)与[12月3日多页面工作日志](records/2026-12-03/work-log.md)。

协作入口：[贡献指南](CONTRIBUTING.md)、[交接](HANDOFF.md)、[工作留痕](records/README.md)。
团队私有仓库：[WaveUpperMan/HongQian](https://github.com/WaveUpperMan/HongQian)，仅所有者与受邀成员可访问；
GitHub Windows CI 最近一次合入 `main` 的运行是 [PR #3 合并后主分支验证（370 项测试 + 7 组主机对照）](https://github.com/WaveUpperMan/HongQian/actions/runs/47041676180)（详见 [综合升级 CI 回执](records/2026-12-03/comprehensive-ci-receipt.json)）；此前 [PR #2 主分支验证（356 项测试）](https://github.com/WaveUpperMan/HongQian/actions/runs/46947887857)、[PR #1 主分支验证（340 项测试）](https://github.com/WaveUpperMan/HongQian/actions/runs/46929340948)、11 月 11 日[操作台验证](https://github.com/WaveUpperMan/HongQian/actions/runs/42997764535)、首次[GitHub主机 CI](https://github.com/WaveUpperMan/HongQian/actions/runs/41477151213)和[发布回执](records/2026-11-03/github-publish.md)记录的是较早版本。
代码采用Apache-2.0；文档许可见[说明](docs/LICENSE.md)。SDK、第三方APK和本地证据大文件
不随Git仓库分发。GitHub Actions仅运行Windows主机测试，不代表鸿蒙编译或设备验收。

**已打通当前支持子集的 APK → 原生 HAP → 鸿蒙模拟器交互链路。**
对象包括自建/独立AI语料及上述固定历史外部APK，均不称为人工盲测。开发者签名、物理真机和
安卓/鸿蒙双端设备对照尚未验收。只执行convert时后续阶段仍为`not_run`；
build验证编译，模拟器脚本另存运行证据，record-emulator再核验并登记对应HAP的结果。

## 本机快速使用（PowerShell）

在本目录执行：

```powershell
.\.venv\Scripts\python.exe -m hongqian doctor
.\.venv\Scripts\python.exe -m hongqian convert artifacts\apks\counter.apk --out output\my-counter
.\.venv\Scripts\python.exe -m hongqian build output\my-counter\harmony
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\verify_host_semantics.py
```

输出目录必须为空，防止覆盖已有工作。build 自动识别本机
`D:/HarmonyTools/DevEco Studio`，使用 D 盘全新英文目录构建，避开 Hvigor 对中文
工程路径的限制；比赛目录和生成工程保留原位。HAP、日志及哈希会复制回生成工程
的 `build-evidence/`。详情见[构建与部署](docs/toolchain.md)。

修改 SDK 参数示例：

```powershell
.\.venv\Scripts\python.exe -m hongqian convert input.apk --out output\new-run --sdk-version '6.0.0(20)'
```

这里的 sdk-version 是最低兼容版本，不固定编译器 SDK。构建使用安装的工具链 SDK。
完整本地验收并编译四个支持样例：

```powershell
.\.venv\Scripts\python.exe scripts\run_validation.py --build
```

启动并连接本地模拟器后，可运行实际交互验证：

```powershell
.\.venv\Scripts\python.exe scripts\verify_harmony_emulator.py --out D:/HarmonyTools/evidence/my-new-run
.\.venv\Scripts\python.exe -m hongqian record-emulator D:/HarmonyTools/evidence/my-new-run/counter/result.json
```

输出目录必须是新的英文路径。每个样例分别登记；该命令会核验当前构建、HAP哈希、
界面结构及截图，拒绝复用旧构建结果。新一次build会重置当前模拟器验收状态。
输入法首次使用页面需要用户本人处理；脚本遇到隐私确认会阻塞，不自动接受。
最新本地结果见[验证记录](docs/verification-20261101.md)。
后续独立语料和真实外部应用检查见[11月2日验证](docs/verification-20261102.md)，
留痕入口为[records](records/README.md)。

APK预检与全面分层迁移示例（预检没有阻塞也不等于可严格等价迁移）：

```powershell
# 严格预检（<= 100 MiB，单 DEX / 0 .so 边界检查）
.\.venv\Scripts\python.exe -m hongqian inspect input.apk --out output\new-inspection

# GB 级深度二进制分析（纯 Python 流式解析 AXML 清单 / MultiDEX / ELF .so 与 NDK 依赖矩阵）
.\.venv\Scripts\python.exe -m hongqian inspect large_commercial.apk --deep --out output\deep-audit

# 全面分层迁移脚手架（生成可编译 Stage-Model ArkUI 多页看板 + NDK CMake/C++ 桥接脚手架）
.\.venv\Scripts\python.exe -m hongqian convert large_commercial.apk --mode hybrid --out output\hybrid-project
.\.venv\Scripts\python.exe -m hongqian build output\hybrid-project\harmony
```

## 重建环境和样例

需要 Python 3.11+、JDK 21（本机已安装）、Node.js，以及网络。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe scripts\bootstrap_tools.py
.\.venv\Scripts\python.exe scripts\build_android_fixtures.py
```

若系统 `python` 是 Windows 应用商店占位符，请改用已安装解释器的实际路径。
工具下载到本目录 `tools/`；引导脚本固定版本并校验官方公布的校验和。
自建 Android 调试密钥只用于本地样例，与鸿蒙签名无关，保存在被 Git 忽略的目录。
样例可重新构建，但时间戳和测试密钥会影响 APK 哈希，不承诺逐字节相同。

## 阅读顺序

- [支持范围与限制](docs/support-matrix.md)
- [中间表示契约](docs/ir-contract.md)
- [第一阶段验收标准](docs/milestones.md)
- [AI 辅助与来源记录](docs/ai-use-log.md)
- [第三方工具与参考](docs/references.md)

验证中使用的源码是独立测试参考，转换器本身只接收 APK。主机 JVM 的 Android API
替身和 Node/V8 的生成逻辑测试均不能替代设备运行，也不能作为性能评测结果。

源码按 Apache-2.0 提供；`docs/` 中本团队撰写的文档按 CC-BY-SA-4.0 提供。
引用的官方文档和第三方工具分别遵循其自身许可，不纳入本团队原创贡献。
