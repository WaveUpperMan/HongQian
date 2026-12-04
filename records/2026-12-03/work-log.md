# 2026-12-03 工作日志：首个外部真实多页面开源 APK（anDOF 1.3，3 Activity）端到端迁移与模拟器验收

## 本轮目标与约束

- 研发决策：本项目核心评估环境面向本地鸿蒙模拟器闭环验证（不依赖物理真机），本轮聚焦攻克首个外部真实多页面（多 Activity）开源 APK 端到端迁移。
- 严格遵守 APK-only 输入边界、通用失闭（fail-closed）原则与不改写上游 APK 原则：转换器只接收原始 APK 及新解码产物，严禁按包名套模板，先冻结独立 JDK 21 行为预期再扩展通用能力，所有中间失败原位保留。
- 明确区分阶段状态：`signing`、`android_device_behavior`、`physical_harmony_device_behavior`、`device_behavior_comparison` 仍如实记为 `not_run`，不将模拟器结果冒充物理真机或签名发布。

## 1. 外部真实多页面候选筛选与基线冻结

- 筛选并排查多份 F-Droid Archive 开源多 Activity APK：
  - 淘汰 `byrne.utilities.converter_1.apk`（*Bodha Converter*，存在 27 条 JADX 反编译警告及实际控制流误反编译，避免污染独立参考）、`com.tum.yahtzee_1.apk`/`com.jorgecastillo.kanadrill_10.apk`（含随机数）、`com.github.cetoolbox_1.apk`（`TabActivity`/`TabHost`）、`de.drhoffmannsoft.pizza_12.apk`/`de.hoffmannsgimmickstaupunkt_21.apk`/`de.hoffmannsgimmicks_13.apk`（自定义 `Canvas` View / `PreferenceActivity`）、`org.uaraven.e_14.apk`/`org.paladyn.mediclog_12.apk`（声明 `<provider>`）。
- 选定第 4 个真实外部开源 APK（首个**外部真实多页面**案例）：**anDOF 1.3**（`org.quovadit.apps.andof_9.apk`，`264,983` 字节，`versionCode=9`，`versionName="1.3"`，许可 `GPL-3.0-only`）：
  - 上游仓库：`https://sourceforge.net/p/andof/code`（tag `v1.3` 对应提交 `38cd5239415f8dd7ba36532a9f5ae644ef4aac50`），官方发布包来自 F-Droid Archive `https://f-droid.org/archive/org.quovadit.apps.andof_9.apk`，SHA-256 `aaff2698bb6b5afb4ceafa7610b75425a3892ac5cb6dcdf7a9490d43d5dec91b`（与 `archive-index-v1.jar` 一致），固定于 `D:\HarmonyTools\external-candidates\20261203\andof-1.3\org.quovadit.apps.andof_9.apk`（不进入 Git）。
  - 包含 **3 个真实 Activity**：入口 `org.quovadit.apps.andof.anDOF`、相机列表 `org.quovadit.apps.andof.Settings`（`ListActivity`，704 款相机 CoC 数据）、镜头列表 `org.quovadit.apps.andof.Lenses`（`ListActivity`，41 款定焦/变焦镜头），共享状态模型类 `Data.java`（持久化 `SharedPreferences("andof")`），0 权限、0 Service/Receiver/Provider、0 `.so`、单 DEX、0 JADX 警告。
  - 签名核验：`artifacts/ext4-mp-20261203/andof-signature`（`apksigner verify` 通过，v1 JAR 签名 `CN=FDroid`，证书 SHA-256 `20c9379d78a0785f0a0d57777a2e52ba14f84f98476125d284888fe16d55d894`）。
  - 未改代码基线预检：`artifacts/ext4-mp-20261203/andof-inspect-v1`（退出码 `0`）。
  - 未改代码真实首轮转换失败（原位保留）：`artifacts/ext4-mp-20261203/andof-convert-v1`（退出码 `2`，`git_head: 11406f33...`，阻塞项 `"Activity launchMode requires lifecycle migration"`）。
  - 独立预期先于实现冻结：`fixtures/external/andof_13/build_reference.py` 在 JDK 21（`Locale.US`）下直接编译原始 APK 的 JADX 反编译 Java（`anDOF.java`/`Settings.java`/`Lenses.java`/`Data.java`/`R.java`）并配合窄 Android API 替身，生成冻结预期 `fixtures/external/andof_13/ui-oracle.json`（SHA-256 `6b74bd28de60f02a2d3cf62f54339eb15153b9bb5871902b1b17d5f5869da268`，5 组多页面轨迹 / 43 快照，记录于 `artifacts/ext4-mp-20261203/andof-reference-v1`）。

## 2. 通用受限能力扩展（失闭设计）

在 `feat/external-multipage-andof` 分支实现通用能力与失闭门禁（均无包名特判）：
- `src/hongqian/decimal_math.py`：新增 IEEE-754 binary32 `parse_float32`（对应 Java `Float.parseFloat` 与 ArkTS `Math.fround`）与受限 `DecimalFormat` 模式解析（`"0.00"`、`"#"`、`#,##0.###"`，未知模式语法失闭拒绝）。
- `src/hongqian/helper_classes.py`：新增受限共享有状态模型类 `StatefulModelHelper`（支持 `()`/`(Context)` 构造、标量字段、1D/2D 常量数组、唯一 store `SharedPreferences`、全部方法前置校验以防未调用方法夹带未支持 API，以及嵌套类型 `SharedPreferences.Editor` 解析）。
- `src/hongqian/semantics.py`：新增 `slider` 与 `list` 控件、`visible` 状态（`visible`/`invisible`/`gone`）、页面 `on_back`、应用级 `shared_state` 与 `arrays2d`、`allow_shared` 与 `void`/`string_array` IR 函数、对应表达式/操作（含 `navigate.finish_current`、`toast`、`open_url`），以及主机轨迹动作 `seek`/`list_click`。
- `src/hongqian/frontend.py`：通用解析 `ListActivity`/`ListView`、`SeekBar` + `OnSeekBarChangeListener`、`ScrollView`、装饰性静态 `ImageView`（`COSMETIC_IMAGE_IGNORED`）、`onCreateOptionsMenu` + `res/menu/*.xml` + `onOptionsItemSelected`、受限字面量 `http(s)` `ACTION_VIEW`（`EXTERNAL_VIEW_INTENT_UNVERIFIED`）、`onKeyDown(KEYCODE_BACK)`、`View.setVisibility`、`Toast.makeText(...).show()`（`TOAST_DISPLAY_APPROXIMATED`）、装箱 `Double`、`new DecimalFormat(pattern)`、`getResources().getString`、`startActivity`+`finish()` 融合、非入口 Activity `activity_title`、经替换跳转后验的次级 `singleInstance`（`SINGLE_INSTANCE_SECONDARY_APPROXIMATED`）及次级自定义 `DEFAULT` filter（`CUSTOM_INTENT_FILTER_IGNORED`）。保留全部既有回归门禁（如入口 Activity 仍阻塞 `singleTask`、1 参 `Intent("android.intent.action.VIEW")` 仍阻塞）。
- `src/hongqian/codegen.py`：生成 `HqShared`、`HqUrlHelper`、`JavaArray` 2D 访问器、`Slider` 步进控制、`List` + `ForEach`（`idx:item` 唯一键防重名冲突）+ `Scroller`、`Visibility.Visible/Hidden/None`、`onBackPress()`、`replaceUrl` 跳转前同步执行 `hqRunPause()` 避免持久化竞态，以及含 `List` 的 `Row`/`Column` 容器自动 `.layoutWeight(1)` / `.height('100%')` 防止溢出到底部系统手势栏。
- `scripts/verify_apk_case.py` 与 `scripts/workbench_ui/app.js`：验证器新增 `seek`（批量步进 + 校验微调）、`list_click`（自动滚动 + 未裁剪边界检查）与 `visible` 断言；操作台补齐 7 项新诊断码中文说明并通过 `node --check`。
- `tests/test_external_multipage_features.py`：新增 16 项单元、端到端合成与失闭测试。

## 3. 中间失败与修复（全部原位保留）

1. `artifacts/ext4-mp-20261203/pytest-v1`（3 失败 / 353 通过）：环境变量中两份旧自建 APK 路径指错目录，以及新测试错误将合法模式 `"#0.0"` 列入非法集合；修正为 `"0#.0"` 并使用准确相对路径后，`pytest-v2` 首次全套 `356 passed in 58.21s`。
2. `artifacts/ext4-mp-20261203/andof-emulator-v1`（`failed_build`，退出码 `1`）：模拟器冷启动占用内存峰值期间 Hvigor Node 触发 `FATAL ERROR: Zone Allocation failed - process out of memory`。
3. `artifacts/ext4-mp-20261203/andof-emulator-v2`（4/43 快照）：`trace-000` 遇模拟器刚开机锁屏（`Error Code:10106102`）；`trace-001` 第 4 步因 `List` 所在的 `Row` 缺垂直 `layoutWeight(1)` 溢出至屏幕底部导航栏，`list_item_15` 被裁剪至 `y=2174..2189`，点击误触发系统“小艺对话”手势提示弹窗阻塞后续轨迹。修复 `codegen.py` 的 `List`/`Row` 边界约束并在 `_list_click` 加入未裁剪边界判定，同时补齐 `test_external_multipage_features.py` 断言。
4. `artifacts/ext4-mp-20261203/andof-emulator-v3`（27/43 快照，前 3 组轨迹 23/23 及第 4 组前 4 步全部通过）：连续数百次单步 `hdc` 调用导致 Windows 端 `hdc.exe` 内存累积耗尽虚拟提交空间（`WinError 1455`），并暴露 `_list_click` 在 `index=0` 处的顶边判定问题。优化 `_seek_slider` 在单次 `hdc shell` 中批量执行最多 15 次步进点击并校验微调。
5. `artifacts/ext4-mp-20261203/andof-emulator-v4`（未签名 HAP 构建成功 `496e8995...`，0/43 模拟器快照）：重启后的模拟器未稳定维持 `10001` 端口导致 HDC 断连。改用先检测 TCP `10001` 端口监听再 `hdc tconn` 与解锁的冷启流程。
6. `artifacts/ext4-mp-20261203/andof-emulator-v5`（人工中止）：前 3 组 23/23 通过，第 4 组第 4 步 `list_click index=0` 暴露 `iy1 >= ly1 + 4` 将齐平顶边的首项误判为顶部裁剪；修正为 `iy1 >= ly1 and iy2 <= ly2` 并核对 `origBounds == bounds`。
7. `artifacts/ext4-mp-20261203/andof-audit-v1`（退出码 `1`）：独立审计脚本对 `pause` 切后台步骤误读 `es["page"]` 字段；修正后运行 `andof-audit-v2`。

## 4. 最终验证与独立审计结论

- **外部真实多页面 APK #4（anDOF 1.3）全量验收**：`artifacts/ext4-mp-20261203/andof-emulator-v6`（原始证据 `D:\HarmonyTools\evaluation\20261203\andof-emulator-v6`，退出码 `0`）：
  - 工程生成：`passed_with_explicit_scope_warnings`（9 条诚实作用域警告，0 静默丢弃）。
  - 主机 IR 对照：`passed`（5 组多页面轨迹 / **43/43 快照**）。
  - 真实未签名 HAP 编译：`passed_unsigned`（HAP SHA-256 `44f437f32800c68c49a40bd2738f39918a2ebfdd611fb72880ebc3caf7e40952`，`bundleName: org.hongqian.migrated.paaff2698bb6b`，`PANDA\x00\x00\x00` 字节码校验通过）。
  - OpenHarmony-7.0.0.105 模拟器交互验收：`passed_emulator`（**5 组轨迹 / 43/43 快照、340 次文本断言、90 次可见性断言含 6 次定焦隐藏 `focal_seek`、3 次 `aa force-stop` 强杀冷重启持久化读回、实测全部 3 个 ArkUI 页面 `pages/Index` / `pages/Page_Settings` / `pages/Page_Lenses`、334 条 HDC 命令**）。
- **事后独立审计**：`artifacts/ext4-mp-20261203/andof-audit-v2`（退出码 `0`）重新校验 `summary.json`、`conversion-report-snapshot.json`、`migration-ir.json`、`oracle-snapshot.json`、HAP 字节码与包名、以及磁盘上全部 43 份原始 `uitest` 布局 JSON 与 43 张 `1320×2232` PNG 截图 SHA-256，全部一致（`audit_passed: true`）。
- **全套测试与历史主机对照**：
  - `artifacts/ext4-mp-20261203/pytest-v4`：**`356 passed in 132.48s`**（启用全部 3 份自建真实 DEX 回归 APK）。
  - `artifacts/ext4-mp-20261203/legacy-host-v3`：**7/7 passed**（`HOST_ONLY`）。
- **未验收边界（诚实保留）**：`signing`、`android_device_behavior`、`physical_harmony_device_behavior`、`device_behavior_comparison` 均为 `not_run`；`Help` 外链（`http://andof.quovadit.org`）带 `EXTERNAL_VIEW_INTENT_UNVERIFIED` 警告且未在闭环模拟器外网浏览器中实测；完整证据索引见 [ext4-multipage-evidence-index.json](ext4-multipage-evidence-index.json)。
