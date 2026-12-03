# 新聊天交接入口

更新于 2026-12-04（**Route A 里程碑 `v0.3-route-a-os-ndk-bridge` + 参赛正式交付材料完备版**）。  
官方参赛信息：**扬州大学** · 队伍 ID `T2026111179912922` · 队伍名 **努力成为旮旯给木高手** · 赛道 **鸿蒙操作系统专项赛** · 官方 GitLab：`扬州大学-T2026111179912922-努力成为旮旯给木高手-鸿迁-project3331748`（Project ID: `47079`）。

最新完成情况：在保留 `v0.2-comprehensive-baseline`（5 外部真实 APK + 2.06 GB 深度解析 + 双模式操作台）基础上，已通过 PR `#4` 合入 **Route A（ELF `.dynsym` 符号级 Bionic/musl ABI 剖析 + 6 大 OS 运行时契约重构 + 真编译双架构 C++17 `OH_NativeXComponent`/`OHAudio`/`hq_bionic_shim` 低延迟 NDK 直通桥）** 并打标签 `v0.3-route-a-os-ndk-bridge`；同步补齐正式设计文档（`docs/DESIGN_DOCUMENT.md`）、OS 教学实验指导书（`docs/OS_TEACHING_LAB_GUIDE.md`）、5 分钟演示视频脚本（`docs/DEMO_VIDEO_SCRIPT.md`）与 15 页可编辑答辩 PPT（`docs/HongQian-Defense-Slides.pptx`）。接手先读本文件与 `AGENTS.md`，再核对 Git、日志和证据；沿用已安装环境。

## 项目与用户约束

鸿迁 HongQian 是APK输入的受限 Android → 原生鸿蒙迁移与行为验证工具，团队3人。
比赛为父目录原始PDF中的鸿蒙操作系统专项，未另行分配具体题目。
用户要求持续推进、全部留痕，不从零重搭环境；失败/修复分批保留、源码与预期隔离，
记录命令/退出码/版本/哈希/AI贡献/Git提交，不能把自建或主机证据冒充真实迁移。
转换器只读取APK及新解码文件，不读取上游工程或按包名套模板；未知业务必须阻塞。

## 最新实际结果

- **2026-12-03 综合迁移引擎升级：GB 级全面分层迁移 + 第 5 个真实外部案例 Block'Buster 1.6（现代 Android 15 可玩游戏）+ 双模式大包操作台**（分支 `feat/comprehensive-migration-engine`，见 [综合升级工作日志](records/2026-12-03/comprehensive-work-log.md)、[综合证据索引](records/2026-12-03/comprehensive-evidence-index.json) 与 [Block'Buster 1.6 案例说明](fixtures/external/blockbuster_16/README.md)）：
  - **纯 Python GB 级深度二进制分析与全面分层脚手架 (`inspect --deep` / `convert --mode hybrid`)**：新增 `src/hongqian/{axml.py, dex_analysis.py, elf_analysis.py, hybrid.py}`。在 2.06 GB 商业 3D 音游 **Arcaea 7.3.1c**（`moe.low.arc`，SHA-256 `93ec16cac536f484ecc37f810d3d95a74976f7f3fc0bdd43d37a04ef84687acc`）上约 8 秒流式解码出 12 Activity / 12 Service / 5 Receiver / 4 Provider / 20 权限 / 2 DEX 16,175 类（业务 43 / 库 14,405）/ 16 `.so` / 122 JNI 钩子 / 4 原生引擎，经真实 Hvigor 6.26.9 编译为未签名 HAP（`140,288` 字节，SHA-256 `bf9c2858ea5f32064006ed8fd172aaeb4da338e33cbdd47f54b7618bbbe7347c`），并在 OpenHarmony-7.0.0.105 模拟器实测安装、启动、Overview/NDK/Routes Tab 切换与 `Page_FacebookActivity` 次级路由跳转（诚实标注 `migration_mode: "hybrid_scaffold"`、`strict_equivalence_verified: false`）。
  - **第 5 个真实外部开源 APK — Block'Buster 1.6（MIT，Android 15 `targetSdk=35`，非计算器可玩游戏）**：新增通用受限本地离线 `WebView` + `assets/` → `@kit.ArkWeb` `Web($rawfile(...))` + `resources/rawfile/` + `BoundedWebViewClientHelper` + `onBackPressed()` + 静态 `android:screenOrientation` 映射（失闭拒绝远程 URL、`addJavascriptInterface`、`evaluateJavascript`、未引用 Client 及非法载荷；经 **Accelerrace 1.6** 实测 `strict` 阻塞、`hybrid` 通过）。`org.asafonov.blockbuster_12.apk`（SHA-256 `26d763ba7360fe0b4bde3e571b7bd92d8a2a05e695f5835e12421e38cfc204d1`）经 `convert` + `build` 编译为未签名 HAP（`336,184` 字节，SHA-256 `8ec1df67e9616d4fa203345a152c2c03229fe9358531a6f34b101eb9f6bda181`，含 9 份 SHA-256 校验通过的 `rawfile` 资源与 `landscape` 配置），并在 OpenHarmony-7.0.0.105 模拟器横屏（`2232×1320`）实测运行可玩打砖块对局（实测截图 `Score: 56` → `New High Score: 58`，DOM Storage 生效，返回键正常退出）。
  - **操作台升级与全量测试**：升级 `scripts/workbench.py` / `workbench_jobs.py` / `workbench_ui/` 支持 `Strict` / `Hybrid` 双模式切换与 `/api/runs/local` 本机大包路径导入（无 100 MiB 限制）；新增 `tests/test_comprehensive_engine.py` 14 项测试；全套本地测试 **`370 passed in 51.71s`**（启用全部 3 份自建 DEX 回归），7 组历史主机对照通过（`legacy-host-v1`）。

- **2026-12-03 首个外部真实多页面开源 APK（anDOF 1.3，3 Activity）端到端验收**（分支 `feat/external-multipage-andof`，见 [12月3日工作日志](records/2026-12-03/work-log.md)、[anDOF 证据索引](records/2026-12-03/ext4-multipage-evidence-index.json) 与 [案例说明](fixtures/external/andof_13/README.md)）：
  - **第四个真实外部开源 APK 案例（首个外部多页面应用）**：`GPL-3.0-only` 许可的 **anDOF 1.3**（F-Droid Archive 官方签名包 `org.quovadit.apps.andof_9.apk`，SHA-256 `aaff2698bb6b5afb4ceafa7610b75425a3892ac5cb6dcdf7a9490d43d5dec91b`，上游 `https://sourceforge.net/p/andof/code` tag `v1.3` 提交 `38cd5239`），包含 **3 个真实 Activity**（`anDOF`、`Settings` 704 款相机 `ListActivity`、`Lenses` 41 款镜头 `ListActivity`）与共享有状态模型类 `Data.java`。
  - 新增通用能力：`SeekBar` + `OnSeekBarChangeListener`、`ListActivity`/`ListView`（`@android:id/list`、`ArrayAdapter`、`setSelection`、`OnItemClickListener`）、`ScrollView`、装饰性静态 `ImageView` 警告、`res/menu/*.xml` 选项菜单与 `onOptionsItemSelected`、`onKeyDown(KEYCODE_BACK)` → `onBackPress()`、`View.setVisibility`、`Toast` 近似警告、受限字面量 `http(s)` `ACTION_VIEW` 外链警告、`DecimalFormat` 模式解析、binary32 `Float.parseFloat`、共享有状态模型类 `StatefulModelHelper`（含 2D 常量数组与唯一 store 持久化）、`startActivity`+`finish()` 融合 `replaceUrl`（跳转前同步 `hqRunPause()`）及次级 `singleInstance` 替换跳转后验警告；操作台同步补齐 7 项新诊断码中文说明。
  - 工程生成（9 条显式作用域警告）、主机对照（5 组多页面轨迹 / 43 快照）、未签名 HAP 构建（SHA-256 `44f437f32800c68c49a40bd2738f39918a2ebfdd611fb72880ebc3caf7e40952`）及 OpenHarmony-7.0.0.105 模拟器端到端多页面验收（**5 组轨迹 / 43 快照、340 次文本断言、90 次可见性断言含 6 次定焦隐藏 `focal_seek`、3 次 `aa force-stop` 强杀冷重启读回、全部 3 个 ArkUI 页面实测通过，334 条 HDC 命令**）均分别留痕并通过事后独立审计（`andof-audit-v2`：43 份布局 + 43 张 `1320×2232` PNG 哈希与字节码重验）。
  - 最新本地全套测试：`pytest-v4` **`356 passed`**（启用全部 3 份自建真实 DEX 回归 APK），原 7 组历史主机对照通过（`legacy-host-v3`）；所有中间失败（`andof-convert-v1`、`pytest-v1`、`andof-emulator-v1`~`v5`、`andof-audit-v1`）全部原位保留。
- **2026-12-02 单页面本地存储迁移与持久化验收**（详见 [12月2日工作日志](records/2026-12-02/work-log.md) 与 [证据索引](records/2026-12-02/evidence-index.json)）：
  - **第二个真实外部开源 APK 案例**：Apache-2.0 许可的 **ND Filter 1.0**（F-Droid Archive 官方签名包 `org.kaziprst.android.ndfilter_1.apk`，SHA-256 `741416710eef221e7ebfb07064ee876a810730eb71815bf7070ad106893a6bd0`，上游 `https://github.com/nciric/NDFilter` 提交 `026ad9b5`）。
  - 工程生成、主机 IR 对照（7 组 / 55 快照 + 825 全网格 0 差异，独立预期由 APK 反编译 Java 在 JDK 21 `Locale.US` 下配合持久化替身冻结于实现之前）、真实未签名 HAP 构建（SHA-256 `dd811bf587a8b47c2b344decd331a5e6d0b97d92e35d265584ea5c1b83ae4ba7`）、OpenHarmony-7.0.0.105 模拟器免签安装与持久化行为验收（**7 组 / 55 界面状态、12 次切后台 `onPause`/`onPageHide` 确认、13 次 `aa force-stop` 冷重启读回通过**）均分别留痕并通过事后独立审计（66 份布局 + 66 张 PNG 哈希重验）。
  - **自建本地存储回归夹具**（`storage-note.apk`，单列，不计入外部应用）：显式点击保存/清空，双隔离 store，1 组 / 11 快照、4 次冷重启读回通过（含 UTF-8 中文“鸿蒙持久化”、未保存强杀丢弃、覆盖写回与 `remove`/`clear`）。
  - 新增能力：受限 `SharedPreferences`（常量 store 名、`MODE_PRIVATE`、`getInt`/`getString`/`getBoolean`、`Editor` 原子提交 `commit`/`apply` → `@kit.ArkData` `preferences` + `flushSync()`）、`onPause()` → `onPageHide()`、显式警告的 `onSaveInstanceState`/`Bundle` 冷启动边界、`NumberPicker` + `R.array` + `RelativeLayout`、常量 `BuildConfig` 与同包无状态纯静态辅助类（`long`、`StringBuilder`、US `format_fixed`）、`verify_apk_case.py` 支持 `select`/`pause`/`restart` 与 `bm clean`。
  - **多页面显式 `Intent` 导航扩展**（分支 `feat/multi-page-navigation`，见 [多页面证据索引](records/2026-12-02/multipage-evidence-index.json)）：支持多 Activity 显式 `Intent` 跳转与 `String`/`int`/`boolean` 参数传递、`finish()`、`onResume()` → `onPageShow()`、多页 ArkUI 路由（`HqRuntime.ets` + `Index.ets` + `Page_<id>.ets` + `main_pages.json`），操作台补齐新诊断码中文说明。自建两页回归 `multipage-ledger.apk`（单列，不计入外部应用）在 OpenHarmony-7.0.0.105 模拟器通过 1 组 / 15 快照、2 次冷重启（含 `finish()` 与 `KEYCODE_BACK` 及跨页存储）；经筛选 121 份 F-Droid 多 Activity 样本均含 `Random`/`Toast`/剪贴板/`Spinner`/`ListView` 等未支持能力，外部真实多页面案例当前为 0。
  - **第三个真实外部开源 APK 案例 — Rule of Three 1.0.1**（分支 `feat/reactive-form-migration`，见 [Rule of Three 证据索引](records/2026-12-02/rdt-evidence-index.json) 与 [案例说明](fixtures/external/rule_of_three_101/README.md)）：Apache-2.0 许可（F-Droid Archive 官方签名包 `de.steinpfeffer.rdt_1.apk`，SHA-256 `b24ceb8f12ab00ba125a565cc01368f8f973035d019fedab50c97b15f2709629`，上游 `https://github.com/jufickel/rdt` tag `v1.0.1`）。新增 `GridLayout`/`Space`/`<requestFocus/>`、动态 `setEnabled`、`TextWatcher.afterTextChanged`、`View.OnFocusChangeListener`、`Set<TextView>`/`HashSet`、US `DecimalFormat` 与不可变 `BigDecimal`/`MathContext.DECIMAL64` 辅助类及空 `onCreateOptionsMenu` 警告。工程生成、主机对照（5 组 / 43 快照）、未签名 HAP 构建（SHA-256 `e16c91a15eabee7ac9dea19c9118b766ac40bf0be9193ab4a653aa1f307662d5`）及 OpenHarmony-7.0.0.105 模拟器端到端行为验收（**5 组 / 43 快照、602 次 `enabled` 断言全部通过，407 条 HDC 命令**）均分别留痕并通过事后独立审计（43 份布局 + 43 张 PNG 哈希重验）。
  - **2026-12-02 本地浏览器操作台端到端验收**（见 [12月2日操作台证据索引](records/2026-12-02/workbench-evidence-index.json)）：在 `http://127.0.0.1:8767/` 实测导入 **ND Filter 1.0**、**Rule of Three 1.0.1** 与 **multipage-ledger.apk**，全部通过预检、中文诊断核对、工程 ZIP 与未签名 HAP 下载逐字节 SHA-256 校验、模拟器可见窗口启动（`scope: emulator_window_visible`，`1320×2232` 截图核验，与多步行为验收分开登记）及 `390×844` 窄屏无水平溢出核验。
  - 最新本地与远端 Windows CI 全套测试：本地 **`340 passed in 46.34s`**（启用 `HONGQIAN_LISTENER_APK`、`HONGQIAN_STORAGE_APK` 与 `HONGQIAN_MULTIPAGE_APK`），原 7 组主机对照通过（`legacy-host-v2`）。三个功能分支已全部通过远程 Windows CI（Run `46818570566` 311 passed、`46825522005` 324 passed、`46923209244` 340 passed），并通过 Pull Request [`#1`](https://github.com/WaveUpperMan/HongQian/pull/1) 合入 `main`（合并提交 `b61682c`），`main` 分支远程 Windows CI Run [`46929340948`](https://github.com/WaveUpperMan/HongQian/actions/runs/46929340948) 亦通过 **`340 passed in 30.99s`** 与 7/7 主机对照，详见 [CI 回执](records/2026-12-02/ci-receipt.json)。所有中间失败（`ndfilter-convert-first`、`ndfilter-emulator-v1`、`multipage-20261202/convert-first`、`rdt-convert-v1`、`rdt-host-build-v2`、`rdt-host-build-v3`、`rdt-emulator-v1` 等）全部原位保留。
- 11月11日完成本地图形操作台。双击根目录的“启动鸿迁操作台.cmd”即可导入 APK。Power Calculator 从浏览器生成工程、构建、安装和启动均已实测。本轮取得真实启动窗口和截图。后台 Service 自建样例在转换时阻塞，Fossify Calculator 在预检时因 JNI 阻塞。本地全套 294 项通过。记录见 [操作台证据索引](records/2026-11-11/workbench-evidence-index.json)及[工作日志](records/2026-11-11/work-log.md)。
- 操作台功能提交 `97470e0` 的远程 Windows 检查通过 294 项测试和 7 组主机对照。新源码证据包 `output/deliverables/HongQian-20261111-workbench.zip` 校验 394 个文件。见 [CI 回执](records/2026-11-11/workbench-ci.json)和[压缩包回执](records/2026-11-11/workbench-package-receipt.json)。
- 首个真实外部案例：MIT许可的Power Calculator历史原始Calculator0.1.apk。
  已完成APK→原生HAP→鸿蒙模拟器：44组/264个界面状态通过，独立主机参考264快照通过。
  包的Manifest versionName实际为1.0；具体来源、哈希和可复现命令见下方案例目录。
- 预期是APK的JADX Java在JDK21中重编译并使用窄Android API替身；不是Android设备，
  也不是找到原始JVM类。验收限ASCII数字/空字符串的指定场景，不宣称完整双端等价。
- 真实DEX匿名监听器自建回归：7个HAP模拟器状态通过；单列，不算第二个外部应用。
- 11月6日版本的本地和远程 CI 曾通过284项测试。后续11月11日操作台版本通过本地及远程 Windows CI 各294项测试和7组主机对照，详见本页上方的[CI回执](records/2026-11-11/workbench-ci.json)。
- 代码提交71d9014；不可变转换报告修复ad701eb。后续文档/回执提交以现场Git为准。
- 新增表格行列、Activity点击接口、受限私有helper、结构证明的私有字段更新桥、
  数字输入double与单一Exception catch。详细限制以支持矩阵/IR契约为准。
- 开发者签名、物理真机、Android设备和双端设备等价、生命周期/性能仍未验收。
- 历史结果仍保留：4个自建样例17步；两份独立AI封存APK首轮0/2，修复后80主机/80模拟器步。
  Fossify Calculator 1.4.0因4种ABI原生库阻塞，无HAP。未知JNI/多DEX/业务仍应阻塞。

## 阅读与证据入口

1. AGENTS.md、README.md、docs/support-matrix.md、docs/ir-contract.md。
2. docs/verification-20261106.md、records/2026-11-06/work-log.md及evidence-index.json。归档复核见records/2026-11-11/work-log.md。
3. fixtures/external/power_calculator_01/README.md：冻结来源、预期和重建参考。
4. docs/toolchain.md、docs/ai-use-log.md；正式提交前重读父目录两份原始比赛PDF。

本轮原始设备证据：D:/HarmonyTools/evaluation/20261106/power-emulator-v1和listener-emulator-v1。
命令/首次失败：artifacts/real-apk-20261105、real-apk-20261106、listener-apk-20261105。
新本地源码/证据包：output/deliverables/HongQian-20261106-evidence.zip，
回执records/2026-11-06/package-receipt.json。旧20261102证据包保持原样。
完整逐字AI交互以原聊天为原始记录。本地包未作比赛上传，大文件不在GitHub仓库。

## 现有环境

项目：D:/2026年操作系统设计赛-华东区域赛-鸿蒙操作系统专项赛道/HongQian。
Python使用.venv/Scripts/python.exe（3.13.1）；JDK21/JADX1.5.6已安装。
DevEco：D:/HarmonyTools/DevEco Studio；SDK API26/26.0.0.105。
模拟器HongQian_API26；镜像7.0.0.107，Guest报告OpenHarmony-7.0.0.105。
镜像/实例在D:/HarmonyTools/Emulator/images、instances。HDC目标127.0.0.1:10001；
若list targets为空，先检查实例并tconn，不要重装。10000被百度网盘使用，不停该服务。
虚拟化、用户实名认证、SDK许可和首次输入法设置已完成；不要重复注册或自动接受新弹窗。
构建自动复制到D盘新英文路径，避开Hvigor中文路径限制；工具和缓存继续放D盘。

```powershell
.venv/Scripts/python.exe -m hongqian doctor
$env:HONGQIAN_LISTENER_APK='artifacts/listener-apk-20261105/build-first/listener-counter.apk'
$env:HONGQIAN_STORAGE_APK='artifacts/storage-20261202/storage-note-build-v1/storage-note.apk'
$env:HONGQIAN_MULTIPAGE_APK='artifacts/multipage-20261202/build-v1/multipage-ledger.apk'
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe scripts/verify_host_semantics.py --out artifacts/new-host-run
```

真实案例使用scripts/verify_apk_case.py（见案例README）。它分别记录转换、主机、构建和
模拟器；不走旧四样例专用record-emulator。输出目录必须新建，不覆盖失败或伪造阶段状态。

## GitHub与下一阶段

https://github.com/WaveUpperMan/HongQian 为私有仓库，main跟踪origin/main。
2026-11-11现场核验写权限账号为所有者WaveUpperMan和合作者KLUOSHEN。
凭据仅在Git Credential Manager；不写入日志、代码或聊天。GitHub连接器无私有访问时，
使用既有本机Git授权；不重新索要密码/token。协作流程见CONTRIBUTING.md。

四个真实外部开源 APK 案例（**Power Calculator 0.1**、**ND Filter 1.0**、**Rule of Three 1.0.1** 与首个外部多页面 3-Activity 案例 **anDOF 1.3**）、三份自建真实 DEX 回归（`listener-counter.apk`、`storage-note.apk`、`multipage-ledger.apk`）与两轮浏览器操作台端到端验收均已完成。

用户已明确本项目比赛演示与运行面向本地鸿蒙模拟器（`HongQian_API26` / `OpenHarmony-7.0.0.105`），不计划投入物理真机验收。为保持技术诚实，报告与证据索引中仍须将 `signing`、`android_device_behavior`、`physical_harmony_device_behavior`、`device_behavior_comparison` 明确记为 `not_run`，不将模拟器免签验收表述为真机或签名发布等价。

### 下一阶段建议（面向比赛提交与答辩演示）

1. **参赛材料与演示整合（高优先级）**：
   - 重读父目录两份原始比赛 PDF，确认最终提交目录结构、视频演示脚本、技术报告与答辩 PPT 要求。
   - 准备基于本地浏览器操作台 + `HongQian_API26` 模拟器的现场/录屏演示链路：涵盖单页持久化（**ND Filter 1.0**）、响应式表单（**Rule of Three 1.0.1**）、外部 3-Activity 多页面（**anDOF 1.3**）与诚实失闭阻塞（**Fossify Calculator 1.4.0** JNI 阻塞 / Service 阻塞）。
   - 由团队成员逐项人工复核操作台界面、诊断文案、技术报告数据与 AI 使用说明章节（`docs/ai-use-log.md`）。
2. **可选技术增强（如赛前时间充裕）**：
   - 在通用失闭框架下按需扩展只读 `Spinner`（静态 `R.array`）或受限静态 `AlertDialog`，进一步丰富外部开源对照矩阵；每项扩展仍须先冻独立 JDK 预期并保留未改代码首次失败证据。
   - 如后续需要真机演示，再在被 Git 忽略的 D 盘路径独立配置 DevEco 自动签名并单独登记 `signing` 与真机阶段字段。

12月2日—3日完整记录见 [12月3日工作日志](records/2026-12-03/work-log.md)、[anDOF 多页面证据索引](records/2026-12-03/ext4-multipage-evidence-index.json)、[12月2日工作日志](records/2026-12-02/work-log.md)、[本地存储证据索引](records/2026-12-02/evidence-index.json)、[多页面证据索引](records/2026-12-02/multipage-evidence-index.json)、[Rule of Three 证据索引](records/2026-12-02/rdt-evidence-index.json)与[12月2日操作台证据索引](records/2026-12-02/workbench-evidence-index.json)。
继续时优先核对本次证据和Git，不重复样本筛选、安装SDK或旧80步验证。
