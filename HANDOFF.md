# 新聊天交接入口

更新于2026-12-03。11月6日完成首个真实 APK（Power Calculator 0.1）模拟器验收，11月11日完成本地操作台，12月2日—3日连续完成：1）单页面本地存储迁移与第 2 个真实外部开源 APK **ND Filter 1.0** 冷重启持久化验收；2）多页面显式 `Intent` 导航与自建两页回归 `multipage-ledger.apk` 模拟器验收；3）响应式表单/动态启用状态/焦点格式化/高精度小数支持与第 3 个真实外部开源 APK **Rule of Three 1.0.1** 43 快照模拟器验收；4）本地浏览器操作台对 3 份 APK 的端到端实测验收。接手先读本文件与 AGENTS.md，再核对 Git、日志和证据；沿用已安装环境。

## 项目与用户约束

鸿迁 HongQian 是APK输入的受限 Android → 原生鸿蒙迁移与行为验证工具，团队3人。
比赛为父目录原始PDF中的鸿蒙操作系统专项，未另行分配具体题目。
用户要求持续推进、全部留痕，不从零重搭环境；失败/修复分批保留、源码与预期隔离，
记录命令/退出码/版本/哈希/AI贡献/Git提交，不能把自建或主机证据冒充真实迁移。
转换器只读取APK及新解码文件，不读取上游工程或按包名套模板；未知业务必须阻塞。

## 最新实际结果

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

三个真实外部开源 APK 案例（**Power Calculator 0.1**、**ND Filter 1.0**、**Rule of Three 1.0.1**）、三份自建真实 DEX 回归（`listener-counter.apk`、`storage-note.apk`、`multipage-ledger.apk`）与两轮浏览器操作台端到端验收均已完成。当前仍明确标注为 `not_run` 的高价值收尾项是**开发者签名与物理鸿蒙真机 / Android 双端真机对照验收**。

### 下一阶段：开发者签名与物理真机验收核查清单（当前均为 `not_run`）

1. **前置准备（严禁将凭据/私钥提交至 Git 或粘贴至日志）**：
   - 准备一台已开启开发者模式与 USB 调试的鸿蒙真机（HarmonyOS 5/6+）及一台对照 Android 真机。
   - 在本机 DevEco Studio（`File → Project Structure → Signing Configs`）由团队成员本人登录已实名华为开发者账号，在**被 Git 忽略的 D 盘路径**（例如 `D:/HarmonyTools/signing/`，绝不放入仓库目录）生成调试证书（`.p12`/`.csr`/`.cer`/`.p7b`）。
2. **真机签名构建与安装（区分于当前未签名 HAP 构建）**：
   - 将已验证的生成工程（建议优先选取 3 个真实外部开源案例：`Power Calculator 0.1`、`ND Filter 1.0`、`Rule of Three 1.0.1`）复制到新的 D 盘英文目录，注入独立签名配置构建 `signed` HAP；核验新 HAP 签名信息及 SHA-256，并在新报告中将 `signing` 由 `not_run` 更新为实测结果（不得复用旧未签名 HAP）。
   - 通过 `hdc list targets` 确认真机序列号（非 `127.0.0.1:10001` 环回模拟器），运行 `hdc -t <真机序列号> install <signed.hap>`，分别记录 `const.ohos.fullname`、`const.product.model`（真机型号）、`const.ohos.apiversion` 与每步 UI 布局/截图。
3. **Android-鸿蒙双端真机行为对照**：
   - 在 Android 真机安装对应原始未修改 APK（核对源 APK SHA-256），按冻结轨迹（如 `ND Filter 1.0` 的 7 组 / 55 快照与强杀冷重启、`Rule of Three 1.0.1` 的 5 组 / 43 快照与动态 `enabled` 状态）逐一执行并采集双端截图与界面输出。
   - 对比 Android 真机、鸿蒙真机与独立 JDK 21 预期三方观察值，单独登记 `harmony_device_behavior`、`android_device_behavior` 与 `device_behavior_comparison` 字段，如遇真机输入法/区域格式/字体缩放/权限弹窗差异，须原位保留现场截图与日志后再分析。
4. **后续能力扩展方向（视真机进度而定）**：
   - 如需争取首个**外部真实多页面**开源 APK，可评估在通用失闭框架下支持只读 `ScrollView` / `Spinner`（绑定静态 `R.array`）/ 受限静态 `AlertDialog`（仅展示字符串资源与确定关闭），优先选取零 `Random`、零剪贴板、许可清晰的 F-Droid 样本并先冻预期。

12月2日—3日完整记录见 [12月2日工作日志](records/2026-12-02/work-log.md)、[本地存储证据索引](records/2026-12-02/evidence-index.json)、[多页面证据索引](records/2026-12-02/multipage-evidence-index.json)、[Rule of Three 证据索引](records/2026-12-02/rdt-evidence-index.json)与[12月2日操作台证据索引](records/2026-12-02/workbench-evidence-index.json)。
继续时优先核对本次证据和Git，不重复样本筛选、安装SDK或旧80步验证。
