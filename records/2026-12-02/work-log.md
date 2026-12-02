# 2026-12-02 单页面本地存储迁移工作日志

目标：沿 `HANDOFF.md` 下一阶段，研究单页面应用的本地存储迁移，选定许可与来源可追溯、持久化行为明确的真实开源 APK，先固定独立行为预期，再实现受限支持，并在已有鸿蒙模拟器中通过“保存 → 强杀重启 → 读回数据”的持久化验收。

## 1. 接手核对与基线

- 阅读 `HANDOFF.md`、`AGENTS.md`、`CONTRIBUTING.md`、`records/2026-12-02/transfer-check.md`、`README.md`、`docs/support-matrix.md`、`docs/ir-contract.md`。
- 起始 Git 状态：分支 `main` 与 `origin/main` 均指向 `f076a603584acd7c1e7d69084695805073a0ab5c`，工作区干净。创建功能分支 `feat/local-storage-migration` 开展本轮开发。
- 本机环境沿用（未重装任何工具链）：
  - `artifacts/storage-20261202/baseline-doctor`（退出码 `0`）：Python `3.13.1`、JDK `21.0.11.10`、JADX `1.5.6`、Node、DevEco Studio `26.0.0.865` / HarmonyOS SDK `26.0.0.105`（API 26）、`hdc.exe` `Ver: 3.2.0f`。
  - `artifacts/storage-20261202/baseline-pytest`（退出码 `0`）：基线 `294 passed in 32.48s`（启用既有 `HONGQIAN_LISTENER_APK`）。

## 2. 真实外部开源 APK 选型、冻结与首轮失败

- 筛选已有候选目录与官方 F-Droid Main / F-Droid Archive 索引（`D:/HarmonyTools/external-candidates/20261202/archive-index-v1.jar`）中无权限、无原生 `.so`、无 AndroidX/AppCompat、直接继承 `android.app.Activity` 且具备真实持久化读写的小型应用。
- 选定 **ND Filter 1.0**（`org.kaziprst.android.ndfilter_1.apk`，54,429 字节，单 DEX 8,804 字节）：
  - 来源：F-Droid Archive `https://f-droid.org/archive/org.kaziprst.android.ndfilter_1.apk`；上游仓库 `https://github.com/nciric/NDFilter`（v1.0 含许可提交 `026ad9b561b95b2773ab3a699c9a3f62144d9ac8`）。
  - 许可：Apache-2.0（`fixtures/external/nd_filter_10/UPSTREAM-LICENSE.txt`，SHA-256 `47b3f8af497c63a097d97188fac5003028fc094759c9110a220e8493d34bdebf`）。
  - APK SHA-256：`741416710eef221e7ebfb07064ee876a810730eb71815bf7070ad106893a6bd0`（与 F-Droid Archive 索引一致）。
  - 签名核验：`artifacts/storage-20261202/ndfilter-signature`（退出码 `0`），`apksigner` 确认 F-Droid 签名证书 SHA-256 `3df23a80f015d02268c56a3ce8c0e61ad064d5634cda623f02d4ceab9633b217`。
  - 持久化机制：`onPause()` 写入 `SharedPreferences("Shared preferences", MODE_PRIVATE)` 的 `SHUTTER_INDEX` 与 `ND_INDEX` 并 `commit()`；冷启动 `onCreate(null)` 读回两值、恢复两个 `NumberPicker` 并重算输出。
- 未改代码前的首轮体检与转换（原位保留）：
  - `artifacts/storage-20261202/ndfilter-inspect-first`（退出码 `0`）：`requires_semantic_analysis`，无原生库、单 DEX。
  - `artifacts/storage-20261202/ndfilter-convert-first`（退出码 `2`）：`apk_analysis: "blocked"`，`native_project_generated: false`，阻塞原因为 `Additional application/library classes require analysis: BuildConfig.java`。

## 3. 独立行为预期冻结（先于转换器修改）

- 编写独立参考生成器 `fixtures/external/nd_filter_10/build_reference.py`（仅编译 APK 新反编译 Java + 窄 Android API 替身与跨重启持久化替身，不读取鸿迁 IR），标注 `APK_JADX_SOURCE_RECOMPILED_JVM_WITH_NARROW_ANDROID_STUBS_LOCALE_US`。
- 首轮冻结 `artifacts/storage-20261202/ndfilter-reference-freeze`（退出码 `0`，输出 `D:/HarmonyTools/evaluation/20261202/ndfilter-reference-v1`）后，对照 `aapt2 dump resources` 发现 JADX 在 `arrays.xml` 中把 `30"` 再转义为 `30\"`。保留 v1 目录，在前端与参考生成器同步实现 Android XML 字符串反转义，并以新批次 `artifacts/storage-20261202/ndfilter-reference-freeze-v2`（退出码 `0`，输出 `D:/HarmonyTools/evaluation/20261202/ndfilter-reference-v2`）复冻 `fixtures/external/nd_filter_10/ui-oracle.json`（SHA-256 `307c60121811701f5420e9ee0d3ac23314056c1a4c11a5049aaadfed9b8c6849`，7 组轨迹 / 55 快照 + 825 组计算网格）。

## 4. 受限本地存储实现与中间失败保留

- 核心改动（不按包名套模板，未知模式全部 fail-closed 阻塞）：
  - `src/hongqian/semantics.py`：扩展 IR v0.1 支持 `storage`（preferences）、`pref_get`、`pref_commit`、`on_pause`、`on_save_instance_state`/`has_saved_state`/`saved_state_get`、`picker` 控件与 `set_picker`、纯静态 `arrays`/`functions`、64 位 `long`、`cast`、`ternary`、`format_fixed`，主机解释器支持 `select`、`pause`、`restart`。
  - `src/hongqian/floating.py`：新增匹配 JDK 21 `Locale.US` 的 `format_fixed` 与 JLS §5.1.3 截断强转 `double_to_int32`/`double_to_int64`。
  - `src/hongqian/helper_classes.py`：新增常量型 `BuildConfig.java` 校验器与同包无状态纯静态辅助类翻译器（支持常量 1D 数组、`StringBuilder`、`Context.getString(R.string.*)`、无递归校验）。
  - `src/hongqian/frontend.py`：支持受限 `SharedPreferences`（`getSharedPreferences`/`getPreferences` + `MODE_PRIVATE` + `getInt`/`getString`/`getBoolean` + `Editor` `put*`/`remove`/`clear`/`commit`/`apply`，未提交或非零 mode 阻塞）、`onPause()`、显式警告的 `onSaveInstanceState`/`Bundle`、`RelativeLayout`、`NumberPicker` + `R.array` 与 Android XML 反转义。
  - `src/hongqian/codegen.py`：将 `storage` 映射至 `@kit.ArkData` `preferences`（`EntryAbility` 注入 `UIAbilityContext` 至 `AppStorage`，`getPreferencesSync` + `putSync`/`deleteSync`/`clearSync` + `flushSync()`），`on_pause` 映射至 `onPageHide()`，`long` 使用 `JavaLong` (`bigint`)，`picker` 生成 `-`/文本/`+` 原生 ArkUI 控件。
  - `scripts/verify_apk_case.py`：扩展支持 `select`、`pause`（发送 `KEYCODE_HOME = 1` 并确认窗口离屏）、`restart`（`aa force-stop` 后不清理数据冷启动读回）以及每条轨迹开始前清理数据的 `bm clean -n <bundle> -d`。
  - 自建回归夹具：`fixtures/android/storage_note` + `scripts/build_storage_fixture.py`（显式点击保存/清空，双隔离 store，覆盖 `String`/`int`/`boolean`、`apply`/`commit`、`remove`/`clear`；单列，不冒充外部应用）。
- 保留的中间失败批次：
  1. `artifacts/storage-20261202/pytest-after-impl-v1`（退出码 `1`，13 项失败）：`ARKTS_DOUBLE` 中新增 `: bigint` 返回类型未被既有浮点测试的 Node 类型剥离正则覆盖。将 `toInt64` 移入 `JavaLong.fromDouble` 后，`pytest-after-impl-v2`（退出码 `0`）`294 passed in 36.23s`。
  2. `artifacts/storage-20261202/pytest-full-v1`（退出码 `1`，2 项失败）：新增 `tests/test_local_storage.py` 中 `make_decoded` 未传 64 位 hex `sha` 及 Node 测试正则未覆盖 `string[]`。修正测试后，`pytest-full-v2`（退出码 `0`）**`311 passed in 40.37s`**（启用 `HONGQIAN_LISTENER_APK` 与 `HONGQIAN_STORAGE_APK`）。
  3. `artifacts/storage-20261202/emulator-launch`：2026-11-25 更新的 `Emulator26.0\.emu_config` 重置协议状态为 `disagree`，`Emulator.exe` 提示用户确认 2026 版 HarmonyOS 软件许可与服务协议。AI 未自动确认，停止进程并保留日志；在用户明确回复“授权”后，以 `emulator-launch-v2` 完成确认。
  4. `artifacts/storage-20261202/ndfilter-emulator-v1`（退出码 `1`，`emulator_snapshots_checked: 0`）：前一条非守护 shell 任务结束时子进程随 Windows 作业对象退出导致 HDC 连接断开。保留原始失败后，改用守护进程 `emulator-launch-v3` 稳定启动 `HongQian_API26` 并以新目录 `ndfilter-emulator-v2` 重跑。

## 5. 分阶段验证结果（严格区分各阶段范围）

| 案例 | 来源类别 | 工程生成 | 主机语义对照 | 未签名 HAP 构建 | 模拟器安装与窗口可见 | 模拟器持久化重启行为验收 |
|---|---|---|---|---|---|---|
| **ND Filter 1.0** (`org.kaziprst.android.ndfilter_1.apk`) | 真实外部开源 APK（F-Droid Archive，Apache-2.0） | 通过（带 4 条显式边界警告） | 通过：7 组 / 55 快照 + 825/825 全网格 0 差异（JDK 21 US 替身） | 通过：`passed_build_unsigned`，HAP SHA-256 `dd811bf587a8b47c2b344decd331a5e6d0b97d92e35d265584ea5c1b83ae4ba7` | 通过：`passed_emulator_unsigned`，OpenHarmony-7.0.0.105 (API 26) 窗口可见 | **通过**：7 组 / 55 快照，12 次切后台 `onPause` 确认 + **13 次 `force-stop` 冷重启读回通过**（379 条 HDC 命令） |
| **storage_note** (`storage-note.apk`) | 自建本地存储回归夹具（不计入外部应用） | 通过 | 通过：1 组 / 11 快照 | 通过：`passed_build_unsigned`，HAP SHA-256 `84d065935a7428c1a9991ebff0578f7a2cf97e2353f2a9d555d10672a2f28818` | 通过：`passed_emulator_unsigned`，OpenHarmony-7.0.0.105 (API 26) 窗口可见 | **通过**：1 组 / 11 快照（含中文 UTF-8“鸿蒙持久化”、未保存强杀丢弃、覆盖写回、`remove`/`clear`），**4 次 `force-stop` 冷重启读回通过**（97 条 HDC 命令） |
| **全套本地测试与旧主机对照** | 主机单元/回归/对照 | — | 通过：`pytest-full-v2` **311 passed in 40.37s**；`legacy-host-v1` 7 组 JVM/Node 对照通过 | — | — | — |

- 独立事后复核：`artifacts/storage-20261202/milestone-audit-v1/audit.json`（退出码 `0`，SHA-256 `0e459dab3b25d973b0533077a57232d98fd24f94247faf912f2301d1e28c4603`）逐一重读两份 `summary.json`、两份不可变转换报告快照、两份 HAP 哈希、全部 66 份实时布局 JSON 与 66 张 PNG（1320 × 2232）哈希、12 次切后台离屏确认与 17 次冷重启读回，全部一致通过。
- 仍未验收项：开发者签名、物理鸿蒙真机、Android 真机运行及双端设备等价、`onSaveInstanceState` 配置变更恢复、多页面迁移。
- 机器可读索引见 `records/2026-12-02/evidence-index.json`。

## 6. 续推：多页面显式 `Intent` 导航、跨页传参与操作台诊断补齐（分支 `feat/multi-page-navigation`）

- **外部多 Activity 筛选结论**：在已有 F-Droid Main 与 F-Droid Archive 索引中筛选 121 份 <120KB 及多份经典无权限 APK（如 `com.tmendes.dadosd_4.apk`、`byrne.utilities.converter_1.apk`、`com.jorgecastillo.kanadrill_9.apk`、`com.quaap.phonefonefun_13.apk`、`com.github.cetoolbox_1.apk`、`fr.pssoftware.scoretarot_20.apk`、`info.staticfree.android.units_8.apk`），JADX 检查确认这些外部多 Activity 样本均同时依赖 `Random`、剪贴板、`Toast`、`Spinner`、`PreferenceActivity`、`ListView` 或 `AppCompat`。遵循项目原则，不删改任何上游应用源码来凑通过，当前外部真实多页面案例仍记为 0。
- **自建两页回归与首轮阻塞**：构建自建两页 + 本地存储回归夹具 `fixtures/android/multipage_ledger`（`scripts/build_multipage_fixture.py`，生成 `artifacts/multipage-20261202/build-v1/multipage-ledger.apk`，SHA-256 `b9810e13a45131e196a7261257cd67f604479234daa8790b26ec01fd6790e1e2`），先冻结独立预期 `ui-oracle.json`（SHA-256 `aadea3ce5168850360847cf328da47f20f6e35cf4c34d7bfb37a55692ac4411b`），并用未修改转换器保留首轮阻塞 `artifacts/multipage-20261202/convert-first`（退出码 `2`：`Exactly one Activity supported`）。
- **核心扩展**：
  - `semantics.py` / `frontend.py` / `codegen.py`：支持 2~16 个直接继承 `android.app.Activity` 的页面（须恰有 1 个 `MAIN`/`LAUNCHER` 入口，次级页允许 `exported="false"`）、显式 `new Intent(this, TargetActivity.class)`（兼容 JADX `(Class<?>)` 强转）、`putExtra(String, int|String|boolean)`、`startActivity`、`getIntent().getStringExtra/getIntExtra/getBooleanExtra`、`finish()` 与 `onResume()`；生成共享 `HqRuntime.ets`、`pages/Index.ets`、`pages/Page_<id>.ets` 与完整 `main_pages.json`，映射到 `this.getUIContext().getRouter().pushUrl/getParams/back` 与 `onPageShow()`。隐式 Intent、未声明目标、未启动 Intent、`startActivityForResult`、非常规 Flag 全部阻塞。
  - `scripts/verify_apk_case.py`：支持多页步骤级 `page` 校验与系统返回键 `{"type": "back"}`（`KEYCODE_BACK = 2`）。
  - `scripts/workbench_ui/app.js`：补齐 `INSTANCE_STATE_COLD_START_ONLY`、`LOCALE_US_DECIMAL_FORMAT`、`DEFAULT_RESOURCE_CONFIG_ONLY`、`INTENT_STRING_EXTRA_EMPTY_DEFAULT` 的中文展示。
- **中间失败保留**：`artifacts/multipage-20261202/pytest-v1`（退出码 `1`，323 passed / 1 failed）捕获 JADX 在真实 DEX 中输出 `(Class<?>) DetailActivity.class` 时 `javalang.tree.Cast` 无 `.selectors` 属性；改为 `getattr(node, "selectors", None)` 后，`pytest-v2`（退出码 `0`）**`324 passed in 51.77s`**，旧 7 组主机对照 `artifacts/multipage-20261202/legacy-host-v1` 全部通过。
- **真实鸿蒙模拟器多页 + 持久化验收（自建回归，单列，不计入外部应用）**：
  - 工程生成、主机对照（15/15）、未签名 HAP 构建（`passed_build_unsigned`，HAP SHA-256 `4e0af8d3e5dffe53a3d2ac2269de3959d7557cc9534f526477f4ad797e1699b6`）、OpenHarmony-7.0.0.105 模拟器安装与多页面行为验收（`D:/HarmonyTools/evaluation/20261202/multipage-emulator-v1`，退出码 `0`）：**1 组 / 15 快照全部通过**（覆盖 UTF-8 字符串+整数+布尔三类 `Intent` 传参、次页状态修改与 `SharedPreferences` 写入、`finish()` 返回自动触发首页 `onPageShow` 刷新、取消返回、系统返回键 `KEYCODE_BACK`、清空与 **2 次 `aa force-stop` 冷重启读回**，共 129 条 HDC 命令）。
  - 事后独立审计 `artifacts/multipage-20261202/milestone-audit-v1/audit.json`（SHA-256 `8923fa3c9a7a01906e8357ae283d26723a0be9902b9c3d1f1df55995deb4620e`）逐一核验全部 15 份布局 JSON、15 张 PNG、HAP 哈希与报告快照，全部通过。索引见 `records/2026-12-02/multipage-evidence-index.json`。

## 7. 续推：第 3 个真实外部开源 APK 迁移（Rule of Three 1.0.1，分支 `feat/reactive-form-migration`）

- **选型与溯源**：从本地 F-Droid Archive 缓存索引中选定 **Rule of Three 1.0.1**（`de.steinpfeffer.rdt_1.apk`，23,895 字节，单 DEX 11,996 字节，零权限、无原生 `.so`，仅 `BuildConfig.java`、`MainActivity.java`、`RuleOfThreeCalculator.java` 三类）：
  - 来源：F-Droid Archive `https://f-droid.org/archive/de.steinpfeffer.rdt_1.apk`；上游仓库 `https://github.com/jufickel/rdt`（tag `v1.0.1`，commit `2be9689d45320284b895841f7d967a96dd106db0`）。
  - 许可：Apache-2.0（`fixtures/external/rule_of_three_101/UPSTREAM-LICENSE.txt`，SHA-256 `eb3d7b5485466acbd81f2b496f595ab637d2792e268206b27d99e793bdb67549`）。
  - APK SHA-256：`b24ceb8f12ab00ba125a565cc01368f8f973035d019fedab50c97b15f2709629`（与 F-Droid Archive 索引一致）；`apksigner` 核验（`artifacts/ext3-20261202/rdt-signature`，退出码 `0`）确认 F-Droid v1 JAR 签名证书 SHA-256 `e79b2696bfbd0e69a7ef3668401a5611ae389c3478bdcbe2c5d9f8b7824c90a8`。
- **首轮失败保留与独立预期先冻**：
  - 未修改代码前：`artifacts/ext3-20261202/rdt-inspect-v1`（退出码 `0`）体检通过；`artifacts/ext3-20261202/rdt-convert-v1`（退出码 `2`）阻塞：`Helper class must not extend/implement or declare constructors: RuleOfThreeCalculator`（原位保留）。
  - 在改动 `src/hongqian/` 前编写独立 JDK 21 参考驱动 `fixtures/external/rule_of_three_101/build_reference.py`（编译 APK 新解包 Java + 窄 Android UI 桩，不读取 IR），冻结 5 组轨迹 / 43 快照（含全部 14 控件文本与动态 `enabled` 状态，覆盖单位镜像、千分位分组、焦点格式化/重编辑、`BigDecimal`/`MathContext.DECIMAL64` 计算、清空必填项、负数与 UTF-8 单位“升/元”及全重置）至 `fixtures/external/rule_of_three_101/ui-oracle.json`（`rdt-reference-v2`，schema `1.0`）。
- **通用能力扩展（无包名模板，未知用法全阻塞）**：
  - 新增 `src/hongqian/decimal_math.py`：`JavaBigDecimal`（`MathContext.DECIMAL64` 16 位 `HALF_EVEN`）与 US `DecimalFormat`（`format`/`parse`）及 `Double.valueOf` 解析，Python 与 ArkTS 实现与 JDK 21 三方 41 项边界对照 100% 一致。
  - `src/hongqian/helper_classes.py`：新增不可变值辅助类 `PureValueHelper`（`private final` 字段 + 单构造 1 对 1 赋值 + 纯 `BigDecimal` 方法 + 受限纯 `toString()` 校验）。
  - `src/hongqian/semantics.py` / `frontend.py` / `codegen.py`：支持 `GridLayout`（按行列归组）与 cosmetic `Space`、`<requestFocus/>`、`android:enabled`、`android:hint`、`Set<TextView>`/`HashSet` 状态集合、`TextWatcher.afterTextChanged` 同步监听、私有内部类/匿名 `View.OnFocusChangeListener`、`setEnabled`/`requestFocus`、零参简单构造、`DecimalFormat` 与 `ParseException` 表达式级回退（`try_expr`）、以及带 `EMPTY_OPTIONS_MENU_IGNORED` 警告的空 `onCreateOptionsMenu`。
  - `scripts/verify_apk_case.py`：扩展支持按步骤校验控件 `enabled` 布尔状态（主机与模拟器同步校验）；`scripts/workbench_ui/app.js` 补齐 `EMPTY_OPTIONS_MENU_IGNORED` 中文说明。
  - 新增 `tests/test_reactive_forms.py` 16 项主机与失闭测试。
- **中间失败保留**：
  1. `artifacts/ext3-20261202/rdt-host-build-v2`（退出码 `1`）：`resolves_type` 对泛型 `Set<TextView>` 提前抛出 `A scalar, nongeneric reference type is required`，修正后复跑。
  2. `artifacts/ext3-20261202/rdt-host-build-v3`（退出码 `1`）：主机 43/43 通过，但 ArkTS 编译报 `Object.is` 属于 `arkts-limited-stdlib` 且字面量相等触发类型无交集错误；改用 `(value === 0 && (1 / value) < 0)` 并常量折叠字符串字面量相等后，`rdt-host-build-v4`（退出码 `0`）通过 `passed_build_unsigned`。
  3. `artifacts/ext3-20261202/pytest-v1`（退出码 `1`，339 passed / 1 failed）：PowerShell 传入含中文绝对路径的 `HONGQIAN_LISTENER_APK` 发生编码失真；改用相对路径后 `pytest-v2`（退出码 `0`）**`340 passed in 46.34s`**，7 组历史主机对照 `legacy-host-v2` 全部通过。
  4. `artifacts/ext3-20261202/rdt-emulator-v1`（退出码 `1`，35/43 通过）：冷启动后首次 `aa start` 命中模拟器锁屏（`Error Code:10106102`）导致 `trace-000` 未拉起，随后 4 组 35/35 全通过。保留失败记录后，以新目录 `rdt-emulator-v2` 完整重跑。
- **分阶段验收结论（Rule of Three 1.0.1，真实外部开源 APK #3）**：
  - 工程生成：通过（含 4 条显式边界警告：`EMPTY_OPTIONS_MENU_IGNORED`、`LOCALE_US_DECIMAL_FORMAT`、`DEFAULT_RESOURCE_CONFIG_ONLY`、`COSMETIC_LAYOUT_ONLY`）。
  - 主机语义对照：通过（5 组 / 43 快照，含全部控件文本与 `enabled` 状态）。
  - 未签名 HAP 构建：通过（`passed_unsigned`，HAP SHA-256 `e16c91a15eabee7ac9dea19c9118b766ac40bf0be9193ab4a653aa1f307662d5`）。
  - OpenHarmony-7.0.0.105 模拟器安装与端到端行为验收（`D:/HarmonyTools/evaluation/20261202/rdt-emulator-v2`，退出码 `0`）：**`passed_emulator`，5 组 / 43 快照、602 次控件 `enabled` 断言全部通过，共 407 条 HDC 命令**。
  - 独立事后审计 `artifacts/ext3-20261202/milestone-audit-v1/audit.json`（SHA-256 `255777c26fa95e12a6437d42555c145d702814aaf899f5a243d936b4b68553cd`）逐一重读 43 份布局 JSON、43 张 `1320×2232` PNG 与 HAP 哈希全部一致。索引见 `records/2026-12-02/rdt-evidence-index.json`。

## 8. 续推：本地浏览器操作台端到端验收（3 份 APK，端口 `8767`）

- 在 `HongQian_API26`（`127.0.0.1:10001`）就绪状态下，启动 `scripts/workbench.py --no-browser --port 8767 --runs D:/HarmonyTools/workbench/runs-20261202`，通过内置浏览器真实操作页面完成全部 3 份 APK 的端到端流程，并验证 `390×844` 窄屏无页面级水平溢出：

| 输入 APK | 来源类别 | 任务 ID | 中文诊断核对 | 下载哈希复核（工程 ZIP / 未签名 HAP） | 模拟器可见窗口启动（`emulator_window_visible`） |
|---|---|---|---|---|---|
| `org.kaziprst.android.ndfilter_1.apk` | 真实外部开源 APK #2 | `10930b67ad164482b6202b03a76cd322` | 状态恢复范围提示、小数格式区域提示、默认资源配置提示、布局提示 | HTTP 下载与磁盘 SHA-256 逐字节一致 | 通过（`1320×2232` 截图与布局已核验；不含 55 步行为重放） |
| `de.steinpfeffer.rdt_1.apk` | 真实外部开源 APK #3 | `a6b37012ef5641a08c3ddf4a17f79100` | 空菜单回调提示、小数格式区域提示、默认资源配置提示、布局提示 | HTTP 下载与磁盘 SHA-256 逐字节一致 | 通过（`1320×2232` 截图与布局已核验；不含 43 步行为重放） |
| `multipage-ledger.apk` | 自建多页回归（单列） | `bb527e3be0ef41c9a1df62225645a594` | 页面字符串参数默认值提示、布局提示 | HTTP 下载与磁盘 SHA-256 逐字节一致 | 通过（`1320×2232` 截图与布局已核验；不含 15 步行为重放） |

- 宿主端复核产物位于 `artifacts/workbench-20261202/audit-v2/verification.json`（保留首轮路径拼接报错目录 `audit-v1`）与 `records/2026-12-02/workbench-evidence-index.json`；本轮操作台启动范围明确限定为 `emulator_window_visible`，`behavior`/`signing`/`physical_device` 均为 `not_run`。

## 9. 续推：GitHub Windows CI 核验与 Pull Request #1 合入 `main`（2026-12-03）

- 用户安装并授权官方 GitHub CLI（`gh 2.106.0`，账号 `WaveUpperMan`，未记录任何 token 或凭据）。
- 通过 `gh run list` 与 `gh run download` 逐一核验三个功能分支的远程 `Windows host validation` 结果并下载日志归档至 `artifacts/ci-20261202/`：
  - `feat/local-storage-migration`（`6a12bc7`）：Run `46818570566`（`success`，`311 passed in 31.13s`，7/7 主机对照通过）。
  - `feat/multi-page-navigation`（`dc60b8c`）：Run `46825522005`（`success`，`324 passed in 34.26s`，7/7 主机对照通过）。
  - `feat/reactive-form-migration`（`11eceeb`）：Run `46923209244`（`success`，`340 passed in 25.60s`，7/7 主机对照通过）。
- 通过 `gh pr create` 创建 Pull Request [`#1`](https://github.com/WaveUpperMan/HongQian/pull/1)（`feat/reactive-form-migration` → `main`），通过 `gh pr merge --merge` 合入 `main`（合并提交 `b61682cc11e57a74ef23fc768a648b9cd5159bb0`），随后等待并核验 `main` 分支触发的 Windows CI Run [`46929340948`](https://github.com/WaveUpperMan/HongQian/actions/runs/46929340948)（`success`，**`340 passed in 30.99s`**，7/7 主机对照通过，下载归档与哈希已登记至 `records/2026-12-02/ci-receipt.json`）。
- 本轮远程 CI 明确仅覆盖 Windows 主机端测试与 JVM/Node 主机语义对照，不替代鸿蒙 SDK 编译、开发者签名或真机行为验收。
