# AI 辅助开发全过程记录

> **参赛队伍**：扬州大学 · `T2026111179912922` · 努力成为旮旯给木高手  
> **记录原则**：本文件由项目工作团队编写并维护，用于按时间线如实披露 **鸿迁（HongQian）** 全研发周期内使用 AI 辅助工具的工具名称、模型版本、使用场景、产出范围、中间失败留痕以及团队人工主导决策与复核边界。

---

## 一、使用工具与分工总览

| 阶段 | 时间范围 | 使用工具与模型 | 主要辅助场景 | 团队人工主导与核验范围 |
| :--- | :--- | :--- | :--- | :--- |
| **阶段 1–2** | 2026-11-01 至 2026-11-11 | **OpenAI Codex**（GPT 系列编码工具） | 仓库初始化、IR/前端/代码生成原型、Power Calculator 0.1 适配、首版浏览器操作台与测试脚手架 | 选题定调（APK-only 失闭边界）、华为开发者实名认证、DevEco/模拟器环境许可确认、测试边界与仓库可见性决策 |
| **阶段 3–5** | 2026-12-02 至 2026-12-04 | **Google Antigravity**（Gemini 4 模型） | 本地存储、多页面、anDOF 3-Activity、GB 级二进制分析（AXML/MultiDEX/ELF）、Block'Buster ArkWeb 游戏、Route A（OS 契约 + C++17 NDK 桥）、测试与参赛材料整理 | 确定全面分层迁移与 Route A OS 契约/低延迟核心路线、现场实操操作台与桌面模拟器驱动缺陷修复、审核合规与学术诚信边界 |

---

## 二、分阶段迭代与 AI 辅助实录

### 2026-11-01：项目立项、原型搭建与首批鸿蒙模拟器实测

- **工具与模型**：OpenAI Codex 桌面应用及内置编码工具（GPT 系列；具体部署子版本以应用实际展示为准，不填写未核实的推测型号）。
- **人工决策与研发推进**：
  1. 本团队提出面向纯血鸿蒙的通用 APK→HAP 迁移设想，重点指出后台保活/推送及系统运行时契约差异；借助 AI 工具调研方舟编译链、DEX、Push Kit 端云流程及既有源码迁移方案后，明确了通用等价转换的客观限制，确定采用“仅 APK 输入、明确支持子集、失闭报错、原生工程生成与端上行为验证”的工程路线。
  2. 在 AI 辅助下建立仓库，下载并按官方校验和核验 JADX 1.5.6 与 Android Build Tools，构建首批自有测试 APK，完成 APK-only 前端、类型化 IR、原生 ArkTS 工程生成器、显式阻塞报告及宿主机测试框架。
  3. 排查并修复 Windows `aapt2` 对中文绝对路径的限制（改为相对路径参数，不搬移比赛目录），并在独立 JVM 验证中补全 `Editable` 返回类型替身。
  4. 团队负责人完成华为个人开发者实名认证，并安装 DevEco Studio `26.0.0.865` / HarmonyOS SDK `26.0.0.105`（API 26）至 `D:/HarmonyTools`。
  5. 针对实际 26.0.0 工具链修正生成器 SDK 配置；针对 Hvigor 拒绝中文工程路径的问题，实现全新英文目录隔离构建副本，完善 `build` 命令、源码与工具版本快照、HAP 字节码结构校验及重建后旧状态重置。四个自建正例全部编译输出未签名 HAP。
  6. 团队成员手动确认下载 SDK 许可协议与首次启动软件许可协议后，下载官方 phone 镜像 `7.0.0.107` 并创建 `HongQian_API26` 实例；排查 10000 端口被百度网盘占用后改用 10001 端口，不干扰原服务。账号密码、验证码与签名材料均由团队成员本地保管，未写入仓库或日志。
  7. 排查首次启动 Hyper-V 校验失败问题：核实 BIOS 虚拟化已开启而 Windows 家庭版 `HypervisorPlatform`/`VirtualMachinePlatform` 未启用，经本机管理员授权启用这两项系统组件并手动重启后，核验 `HypervisorPresent=true` 与 WHP 加速就绪；在冷启动 `301` 错误与锁屏状态下等待 `bootevent.boot.completed=true` 后完成安装启动。
  8. 编写基于设备内置 UITest 的端上验证脚本，保留逐步骤布局 JSON、PNG 截图与命令日志。`counter` 与 `counter_variant` 率先通过；`echo`/`sum` 遇小艺输入法首次隐私页面时脚本按规阻塞，待测试人员手动确认隐私页面后改用经验证的 `Ctrl+A`/`Delete` 与硬件文本事件复测，4 个自建正例共 17 个界面状态检查全部通过（首次输入法阻塞失败批次与截图原位保留，未覆盖）。
  9. 实现 HAP 哈希绑定的 `record-emulator` 及构建/界面/截图一致性核验。阶段末本地自动化测试达到 **102 项通过**。

---

### 2026-11-02：全过程留痕、独立封存语料盲测与匿名监听器扩展

- **研发推进与 AI 辅助范围**：
  1. 建立 `records/` 工作留痕规范、逐轮证据目录及带逐文件 SHA-256 校验的本地证据打包脚本，确保全过程可复查。
  2. 采用输入隔离方式，由独立编码流程仅依据公开规范制作 2 份封存测试 APK，在冻结原始转换器与预期后揭示源码。首轮 2 例均阻塞（原位保留失败结果），揭示后定位到 `findViewById` 内联接收者的通用覆盖缺口。
  3. 进行只读代码审计，排查错误签名、缺失 `super`、Manifest 运行时约束与 Unicode 数字解析问题；拆分并行的编码任务如遇工具额度中断，均统一收口续接并原位保留中间失败日志。
  4. 新增通用内联控件解析、运行时契约阻塞、Java 参考数字解析及独立挑战验证脚本。原始 JVM 类 80 快照、转换后 IR 80 快照、鸿蒙模拟器 80 界面状态及既有 7 组主机对照全部通过。针对 Windows HDC 参数传输损坏 emoji 的首次探针失败，改用 UTF-8 文件与带引号的设备端参数传输并实测通过，未修改原 APK 或预期迁就测试。
  5. 获取官方 GitHub 发布的 `Fossify Calculator 1.4.0` 并核验 SHA-256；静态预检准确识别 4 种 ABI 原生库并失闭阻塞，不输出假 HAP 或迁移成功声明；归档仅存来源与检查报告，不分发第三方 APK。本轮本地测试达 **165 项通过**。
  6. 后续在既有工具链上重新核验旧证据包（1,260 文件、80 步界面与两份 HAP），新增受限匿名按钮监听器与 37 项主机测试，经只读复审后全套达 **202 项通过**（此时尚未跑动态监听器真实 APK/HAP，故不沿用旧 80 步结论）。
  7. 同步筛选外部上游开源样本，未删改任何第三方应用代码凑通过。

---

### 2026-11-02 至 11-03：GitHub 团队协作仓库建立与私有化调整

- **工具操作与权限边界**：
  - 为方便团队协作与远程 CI 回归，在 GitHub 建立 `WaveUpperMan/HongQian` 仓库，在 AI 辅助下补齐 Windows 主机 CI 工作流、`.gitignore` 规则并完成全历史敏感文件审计。
  - 仓库创建与本机 Git Credential Manager 设备授权均由团队负责人亲自完成，敏感认证凭据未写入仓库或任何日志；本地证据大文件、第三方 APK、SDK 与签名材料均不上传。
  - 首次推送完整历史至 `main` 后，远程 GitHub Actions Windows CI 运行 202 项测试与 7 组 JVM/Node 主机对照全部通过。
  - 同日根据竞赛阶段保密需要，通过本机已授权的 Git 凭据调用 GitHub 官方 REST 接口将仓库可见性调整为 `private=true`，核查成员权限并更新说明文档，原始变更前后状态与 HTTP 响应保留于 `artifacts/github-private-20261103/change-v1`。详细过程见 `records/2026-11-02/github-publish.md` 与 `records/2026-11-03/github-publish.md`。

---

### 2026-11-05 至 11-11：首个真实外部开源 APK（Power Calculator 0.1）与本地操作台

- **真实外部案例 #1（Power Calculator 0.1，MIT）**：
  - 筛选并固定 MIT 许可的 `Power Calculator 0.1` 历史原版 APK；记录未改代码时的首次转换失败后，借助 AI 辅助扩展通用 `TableLayout`/`TableRow`、注册 `this` 的点击接口、私有 helper 与字段更新桥、`Double.parseDouble` 与有限异常捕获，严禁按包名套模板。
  - 独立预期基于 APK 反编译 Java 在 JDK 21 重编译生成（明确说明不同于原始源码或 Android 真机）。修复测试转义/CRLF 及证据路径引用问题，首次失败均原位保留。
  - 端到端实测通过 **44 组 / 264 个主机与鸿蒙模拟器界面状态**，自建真实 DEX 匿名监听器 7 步回归单列通过；本地与远程 CI 全部 **284 项测试通过**。11 月 11 日复核全部 271 份布局、271 张 PNG 与 HAP 哈希并归档本地证据包。
- **本地图形化操作台（2026-11-11）**：
  - 选定本机回环浏览器作为操作台形态，复用 CLI 与 HDC，实现 APK 导入、阶段诊断、工程与 HAP 下载、模拟器启动和独立任务目录留痕；补齐 10 项主机回归并执行桌面与窄屏浏览器自动化验证，Service 与 JNI 负例正常阻塞。本轮本地及 Windows CI 达 **294 项通过**。

---

### 2026-12-02：工具链迁移至 Antigravity、本地存储与多页面架构扩展

- **工具与模型切换**：本阶段起引入 **Google Antigravity（Gemini 4 模型）** 协助后续研发。切换前先核对 Git 提交基线（`decdec63`，工作区干净）与既有日志，沿用既有工具链未重装环境。
- **单页面本地存储与真实外部案例 #2（ND Filter 1.0，Apache-2.0）**：
  1. 启动 `HongQian_API26` 模拟器遇到 2026-11-25 更新后的软件许可协议确认弹窗时，暂停执行并保留阻塞日志，由团队成员手动确认协议后继续。
  2. 筛选并核验 F-Droid Archive 官方签名的 **ND Filter 1.0**（`org.kaziprst.android.ndfilter_1.apk`），保留未改代码首次阻塞记录，提前用 JDK 21 独立冻结预期（修正 JADX 对 XML `\"` 转义差异后在 v2 复冻 7 组 / 55 快照 + 825 全网格）。
  3. 实现通用受限 `SharedPreferences` → `@kit.ArkData` `preferences` + `flushSync()`、`onPause` → `onPageHide`、`NumberPicker`、`RelativeLayout`、常量 `BuildConfig`、纯静态工具类、`long`/`StringBuilder`/US `format_fixed` 及自建 `storage-note.apk` 回归，保留 2 次中间测试失败与首次模拟器守护进程退出失败。最终 **ND Filter 1.0** 在模拟器完成 **7 组 / 55 快照（含 12 次切后台与 13 次 `aa force-stop` 冷重启读回）**、`storage-note.apk` 完成 1 组 / 11 快照（4 次冷重启），全部 66 份布局、66 张 PNG 与 HAP 哈希独立复核通过。全套测试达 **311 项通过**。
- **多页面显式 `Intent` 导航与自建多页回归（`multipage-ledger.apk`）**：
  - 筛选 121 份 F-Droid/Archive 多 Activity 开源 APK 后发现当时候选均依赖尚未覆盖的系统组件，坚持不删改第三方代码凑通过；先实现通用多 Activity 清单、显式 `Intent` 传参、`finish()`/`onResume()` → `onPageShow()`、`router` 多页代码生成与操作台中文诊断，并通过自建两页回归 `multipage-ledger.apk` 完成 **15/15 模拟器界面状态（含 2 次冷重启）**，单列归档不冒充外部真实应用。全套测试达 **324 项通过**。
- **响应式表单、高精度小数与真实外部案例 #3（Rule of Three 1.0.1，Apache-2.0）**：
  1. 选定并验签 F-Droid Archive 发布的 **Rule of Three 1.0.1**（`de.steinpfeffer.rdt_1.apk`，SHA-256 `b24ceb8f...`），保留首次阻塞并由 JDK 21 独立冻结 5 组 / 43 快照预期。
  2. 新增 `src/hongqian/decimal_math.py`（`JavaBigDecimal` / `MathContext.DECIMAL64` 与 US `DecimalFormat` 与 JDK 21 / Node 三方逐位对齐），扩展不可变值辅助类、`GridLayout`、动态 `setEnabled`、`TextWatcher`、`OnFocusChangeListener` 与 `verify_apk_case.py` `enabled` 断言；原位保留 4 次中间失败后，在模拟器完成 **5 组 / 43 快照及 602 次控件 `enabled` 断言**（407 条 HDC 命令），全套测试达 **340 项通过**。
  3. 同步在 `http://127.0.0.1:8767/` 实测浏览器操作台导入 **ND Filter 1.0**、**Rule of Three 1.0.1** 与 **multipage-ledger.apk**，逐项验证预检、中文诊断、未签名 HAP 构建、模拟器可见窗口启动（`scope: emulator_window_visible`）、窄屏布局与下载文件逐字节 SHA-256（索引见 `records/2026-12-02/workbench-evidence-index.json`）。

---

### 2026-12-03：首个外部多页面应用、GB 级全面分层引擎与 Route A 低延迟 NDK 直通桥

- **真实外部案例 #4 — 首个外部 3-Activity 多页面应用（anDOF 1.3，GPL-3.0-only）**：
  - 结合赛题仅要求在鸿蒙虚拟机/模拟器运行、不依赖物理真机的评估条件，集中攻克外部真实多页面应用。排查多份 F-Droid Archive 候选后选定并验签 **anDOF 1.3**（`org.quovadit.apps.andof_9.apk`，SHA-256 `aaff2698...`，含 `anDOF`/`Settings`/`Lenses` 3 个 Activity），留存首次阻塞并由 JDK 21 冻结 5 组 / 43 快照预期。
  - 扩展 `SeekBar`、`ListActivity`/`ListView`、`res/menu`、`onKeyDown(KEYCODE_BACK)` → `onBackPress()`、`View.setVisibility`、`Toast`、`StatefulModelHelper` 共享状态模型与 binary32 `parse_float32`。原位保留 Hvigor 开机内存不足、`Row` 内 `List` 溢出、HDC 内存累积等全部中间失败；逐一修复后，在模拟器通过 **5 组多页面轨迹 / 43 快照、340 次文本断言、90 次可见性断言（含 6 次定焦隐藏）、3 次冷重启读回**（334 条 HDC 命令），独立审计 43 份布局与 43 张 PNG 全部一致。全套测试达 **356 项通过**。
- **GB 级全面分层引擎与真实外部案例 #5 — 现代 Android 15 可玩游戏（Block'Buster 1.6，MIT）**：
  - 围绕团队确立的“突破小型计算器局限、面向复杂商业包与现代游戏构建全面迁移工程”目标，引入本地 2.06 GiB 商业 3D 音游压测样本（**Arcaea 7.3.1c**，`moe.low.arc`，绝不入库分发）驱动引擎架构跃迁：
  1. 实现纯 Python GB 级流式二进制剖析模块 `axml.py`、`dex_analysis.py`（解决 `applicationId` 与业务包名不一致分类问题）与 `elf_analysis.py`，以及 `hybrid.py` 分层脚手架生成器（显式标注 `migration_mode: "hybrid_scaffold"`、`strict_equivalence_verified: false`）。在 2.06 GiB 样本上秒级解出 12 Activity / 12 Service / 5 Receiver / 4 Provider / 20 权限 / 2 DEX 16,175 类 / 16 `.so` / 122 JNI 钩子 / 4 原生引擎，编译为未签名 HAP（`140,288` B）并在模拟器实测看板 Tab 与次级路由跳转。
  2. 通用实现受限离线 `WebView` + `assets/` → HarmonyOS `@kit.ArkWeb` `Web($rawfile(...))` + SHA-256 `rawfile/` + `onBackPressed()` + 横竖屏映射（严格失闭拒绝远程 URL、`JavascriptInterface` 与 `SensorManager`，经 **Accelerrace 1.6** 正反对比验证）。**Block'Buster 1.6**（Android 15，`targetSdk=35`）编译为 `336,184` B 原生未签名 HAP 并在模拟器横屏（`2232×1320`）实测可玩打砖块对局通过（`Score: 56` → `New High Score: 58`）。
  3. 升级操作台支持 `Strict`/`Hybrid` 双模式与 `/api/runs/local` 本机大包路径流式导入。全套测试达 **370 项通过**，合入 `main` 并打标签 `v0.2-comprehensive-baseline`。
- **Route A 专项升级（OS 运行时契约重构 + 真编译双架构低延迟 NDK 直通桥）**：
  - 在团队实操操作台与桌面模拟器并明确“从操作系统运行时契约断裂（后台冻结、Binder IPC、Bionic vs musl）和打破容器延迟（卓易通高延迟痛点）出发深化系统能力”后，新建 `feat/route-a-os-runtime-ndk-lowlatency` 分支实施：
  1. **桌面实操问题修复**：排查并修复后台拉起 `Emulator.exe` 无可视化窗口及 `.cmd` 编码截断问题；实现 `scripts/workbench_jobs.py` 自动 `hdc tconn`，新增纯 ASCII+CRLF 一键脚本 `启动鸿蒙模拟器.cmd` 与 `scripts/wait_emulator_ready.py`（通过 `ShellExecuteW(..., SW_SHOWNORMAL)` 独立弹出桌面模拟器窗口）。
  2. **ELF `.dynsym` 符号级 ABI 剖析与 6 大 OS 契约引擎**：升级 `elf_analysis.py` 解析所有 `SHN_UNDEF` 导入符号（剥离 `@LIBC` 后缀），在 2.06 GiB 商业音游 16 `.so` / 1,854 条未定义符号中精确归类 **88 个唯一 Android/Bionic 关键 ABI 符号**（含 7 个 Bionic 专有符号）；新增 `runtime_contracts.py` 输出 `RUNTIME_CONTRACTS.md` 及可编译的 `BackgroundContractBridge.ets` / `IpcWantContractBridge.ets`。
  3. **真编译双架构 HarmonyOS C++17 NDK 直通桥**：新增 `ndk_bridge.py`，自动配置 `externalNativeOptions`（`abiFilters: ["arm64-v8a", "x86_64"]`）并在 `toolchain.py` 增加 HAP 内 `libs/*/*.so` ELF 魔数校验；经真实 Hvigor `6.26.9` + HarmonyOS LLVM/CMake 编译输出 `2,976,364` B 未签名 HAP（SHA-256 `9a8285d1...`），实打实编入 `arm64-v8a/libhq_native_bridge.so`（`107,064` B）与 `x86_64/libhq_native_bridge.so`（`106,904` B）。
  4. **模拟器微秒级延迟实测与合入**：运行 `scripts/verify_route_a_ndk_emulator.py` 在 OpenHarmony 7.0.0.105 模拟器验证 `GLES Renderer: Mali-G77`、`Surface: READY (1224x630)`、6/6 跨轨直接原生触控延迟 **Last `0.95 ms`（`950 µs`） / P50 `2.21 ms`（`2,211 µs`） / P95 `8.90 ms`（`8,898 µs`）** 及 `OHAudio` 48kHz S16LE 渲染流运行（诚实回显 `Mode: NORMAL (requested FAST)`）。通过 GitHub PR `#4`（Windows CI Run `47104520825` 与 `47104532707` 双绿）合入 `main` 并打标签 `v0.3-route-a-os-ndk-bridge`。

---

### 2026-12-04：参赛文档汇编、合规审查与官方仓库提交

- 依据官方《技术方案》与《章程》要求，在 AI 辅助下系统梳理并定稿《系统设计实现文档》（`docs/DESIGN_DOCUMENT.md`）、《操作系统教学实验指导书》（`docs/OS_TEACHING_LAB_GUIDE.md`）、《5 分钟演示视频脚本》（`docs/DEMO_VIDEO_SCRIPT.md`）、《答辩 PPT 大纲》（`docs/DEFENSE_PPT_OUTLINE.md`）与 15 页可编辑答辩 PPT（`docs/HongQian-Defense-Slides.pptx`），同步更新 `README.md`。
- 完成全仓库提交合规审查（确认零 `.apk`/`.hap`/私钥/外部 PDF，零超大文件，全套测试 **375 passed**），规范化团队 Git 提交身份并同步至官方竞赛 GitLab 仓库与 GitHub 备份仓库。

---

## 三、诚实边界与未验收项声明

本团队在全套代码、文档、报告与答辩材料中严格坚持以下诚信边界，不夸大、不伪造验证结论：

1. **商业闭源原生库边界**：`hybrid_scaffold` 模式生成的 ArkUI 看板、OS 契约桥与 `libhq_native_bridge.so` 原生低延迟验证桥明确标注 `strict_equivalence_verified: false`，不包含也不宣称无源码等价运行闭源商业游戏本体（如 `libcocos2dcpp.so` / `libfmod.so`）。
2. **未验收设备与签名项**：本项目面向本地鸿蒙模拟器闭环验收，`signing`（开发者真机签名）、`android_device_behavior`（物理安卓机行为）、`physical_harmony_device_behavior`（物理鸿蒙真机行为）及 `device_behavior_comparison`（双端物理真机对照）在所有报告与回执中均如实标注为 `not_run`。
3. **测试样本统计隔离**：自建样例、独立封存盲测样本与真实外部开源 APK 均分开统计、单列归档，不混计“通用迁移成功率”。
4. **原始留痕完整可查**：本文件与 `docs/DESIGN_DOCUMENT.md` 第 7 章、答辩 PPT 第 14 页及 `records/` 目录相互印证，所有中间失败日志、实测回执与自动化证据均原位保留，可供评委复查核验。
