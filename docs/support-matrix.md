# 当前受限原型支持范围

这里的“通过”表示当前语法与依赖分析没有发现阻塞，并非整个应用已等价迁移。

| 方面 | 实现范围 | 未覆盖部分 |
|---|---|---|
| 输入 | 单 APK、单 DEX、1~16 个直接继承 android.app.Activity 的类（多 Activity 须恰有 1 个 MAIN/LAUNCHER 入口）；常量型 BuildConfig 与同包无状态纯静态工具类 | splits、multidex、AndroidX/Compose、加壳、动态加载、任意第三方库类 |
| UI | LinearLayout 行/列、无跨列表格 TableLayout/TableRow、RelativeLayout（近似线性排列）、TextView、Button、EditText、NumberPicker（步进与文本显示）、基础字符串与字符串数组资源 | 自定义 View、跨列、完整布局尺寸/定位与主题、图片、富文本交互、横屏与非默认语言资源 |
| 事件 | XML android:onClick；onCreate 顶层一次性注册匿名 View.OnClickListener 与 NumberPicker.OnValueChangeListener；Activity 实现 View.OnClickListener 并注册 this | 条件/嵌套/动态替换监听器、View 参数使用、其他接口、lambda、异步回调 |
| 字段 | int、boolean 与非 null String，常量初值；static final 标量常量与工具类一维常量数组 | 对象图、可变数组、非常量 static、复杂构造和类初始化 |
| 计算 | int32/int64(long) 加减乘除余、比较、if、三元表达式、字符串拼接与 StringBuilder；受限 double 表达式、JLS 截断强转与受限 US 小数 `String.format("%.Nf")`；单一未使用 Exception catch；私有无参 void helper（含监听器调用的 JADX 提升 helper）与同包无递归纯静态方法；结构可证明的标量更新桥 | float、浮点状态字段、循环、递归、finally/多 catch、本地化数字格式、一般对象方法 |
| 本地存储 | 单页面受限 `SharedPreferences`（`getSharedPreferences(常量名, MODE_PRIVATE)` / `getPreferences(MODE_PRIVATE)`、`getInt`/`getString`/`getBoolean`、`Editor` `putInt`/`putString`/`putBoolean`/`remove`/`clear` 配合 `commit()`/`apply()`）映射至 `@kit.ArkData` `preferences`（`getPreferencesSync` + `putSync`/`deleteSync`/`clearSync` + `flushSync()`） | 非零 mode、动态 store 名、未提交 Editor、StringSet/float/long prefs、SQLite、任意文件 I/O、ContentProvider、跨进程/加密存储 |
| 输入输出 | 字段、启动阶段顶层局部变量或直接类型转换 findViewById 控件读写；匿名回调可捕获不重绑局部控件；getText().toString、String.valueOf、Integer.toString/parseInt、Long.toString、setText(CharSequence)、NumberPicker setValue/getValue；仅对已证明 inputType=number 的直接输入支持 Double.parseDouble | 控件重绑、任意对象接收者、回调内局部声明、setText(int 资源 ID)、完整浮点字符串语法、复杂文本方法 |
| 生命周期与多页面 | 首次创建的 UI 绑定与支持范围内初始化、`onResume()` → ArkUI `onPageShow()`、`onPause()` → ArkUI `onPageHide()`；显式 `new Intent(this, TargetActivity.class)` 配合 `putExtra(String, int/String/boolean)` + `startActivity`、`getIntent().getStringExtra/getIntExtra/getBooleanExtra`、`finish()` → ArkUI `router.pushUrl` / `router.getParams` / `router.back`（生成多页 `main_pages.json` 与共享 `HqRuntime.ets`）；显式解析并警告 `onSaveInstanceState(Bundle)` / `savedInstanceState != null`（冷启动仅走 `SharedPreferences` 恢复） | 隐式 Intent、URI/Action/Flag、`startActivityForResult`/`setResult`、Fragment、旋转/配置变更或进程回收后的 Bundle 恢复、完整前后台状态机 |
| 后台与推送 | 检测 Manifest Service/Receiver/Provider 等并阻塞 | 不生成后台保活或服务端推送迁移实现 |
| 原生依赖 | 检测 APK 中的 .so 并阻塞 | JNI、Android ABI/libc 适配 |
| 鸿蒙输出 | ArkTS/ArkUI 工程、资源与配置；实际 SDK 编译的 unsigned HAP；自建样例及已冻结外部开源 APK 的模拟器安装与交互验证 | 开发者签名、物理真机、跨平台设备行为对照未验收 |

Java `int` 采用32位有符号溢出、向零截断除法、同符号规则的余数。
`Integer.parseInt` 不会把空格、空字符串、十六进制文本静默变成数字。
解析数字字符按JDK21的BMP Character.digit(char,10)参考行为处理，包括全角与阿拉伯数字；
按UTF-16字符语义拒绝辅助平面的数学数字。Java/Node/Python主机对照已验证，不代表
已在每个Android版本的Unicode数据库上逐一运行。
异常在主机测试中应显式暴露；真实设备上的异常表现仍需验证。

2026-11-06 全套284项本地测试通过，包括真实DEX匿名监听器APK回归、通用前端拒绝用例、
浮点主机参考和案例验证器。匿名监听器的私有字段编译器桥首次失败原样保留后修复。
旧80步结果不覆盖本次扩展；本轮实际HAP与模拟器状态以11月6日验证记录为准。

2026-12-02 本地存储扩展后全套311项本地测试通过（含原有294项及新增17项本地存储、NumberPicker、纯静态辅助类、JLS 截断强转/US `format_fixed` JDK 21/Node 对照与真实 DEX `storage-note.apk` 回归），原有7组主机对照继续通过。
第二个真实外部开源 APK 案例 **ND Filter 1.0**（F-Droid Archive，Apache-2.0，SHA-256 `741416710eef221e7ebfb07064ee876a810730eb71815bf7070ad106893a6bd0`）已独立完成工程生成、825 全网格与 7 组/55 快照主机 IR 对照、实际未签名 HAP 编译、OpenHarmony 7.0.0.105 模拟器安装、12 次切后台 `onPause`/`onPageHide` 保存与 13 次 `aa force-stop` 冷重启读回验收（55/55 模拟器快照通过）。
自建 `storage-note.apk` 回归另完成 1 组/11 快照、4 次冷重启读回验收（单列，不计入外部应用）。
`SharedPreferences` 仅支持常量 store 名与 `MODE_PRIVATE`（`0`），`onSaveInstanceState`/`savedInstanceState != null` 仅解析校验并发出冷启动边界警告，不声称配置变更恢复、SQLite、文件 I/O、真机签名或双端设备等价。

2026-12-02 续记（多页面显式 Intent 导航）：扩展支持多 Activity 清单与显式 `Intent` 跳转/参数传递/`finish()`/`onResume()`，操作台补齐新诊断码中文说明。全套本地测试增至 324 项通过（含 `listener-counter.apk`、`storage-note.apk`、`multipage-ledger.apk` 三份真实 DEX 自建回归），原有 7 组主机对照继续通过。筛选 121 份 F-Droid/Archive 多 Activity 开源 APK 后，现有外部样本均依赖 `Random`/剪贴板/`Toast`/`Spinner`/`PreferenceActivity`/`ListView` 等未支持能力，均未改写上游应用凑通过；多页面端到端模拟器验收目前由自建 `multipage-ledger.apk` 承担（1 组 / 15 快照、2 次冷重启、含 `finish()` 与系统返回键及跨页 `SharedPreferences` 读写，单列，不计入外部真实应用）。

double输入限定ASCII数字或空字符串，空值走异常分支；允许运算产生NaN/Infinity。
超过1万个binary64文本和1510组解析输入通过JDK21/Python/Node主机对照，不是全值证明，
也不代表全部Android版本的浮点格式化或输入法等价。不能将30组绕过输入过滤的API探针
混入Power Calculator的44组UI域验收。

模拟器已实际验证计数、复位、文本回显及输入变化不提前更新结果、int32加法溢出。
独立AI语料另验证中文、emoji、空输入及长序列，80个模拟器状态检查通过。
这不覆盖完整生命周期、异常崩溃表现、所有输入法行为或物理设备性能。

转换器会拒绝未知业务语句，不允许静默丢掉调用后仍报告成功。
当前分析并不证明动态代码不存在，未识别出的复杂 Android 行为仍是研究限制。
原四样例为项目自建；另有两个独立AI封存样例在首次失败、揭示并修复后通过，
不能称为人工盲测。真实外部Fossify Calculator因Android原生库阻塞。
本轮Power Calculator使用固定历史原始APK，来源、预期和复现说明见
[案例目录](../fixtures/external/power_calculator_01/README.md)；不会扩展成任意现代APK支持声明。
