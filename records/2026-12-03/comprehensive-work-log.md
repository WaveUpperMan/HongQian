# 2026-12-03 综合引擎升级工作日志：GB 级全面分层迁移引擎 + 现代 Android 15 游戏（Block'Buster 1.6）+ 双模式大包操作台

## 1. 背景与挑战

本团队在本地测试目录引入一份 **2.06 GB 商业 C++ 3D 音游 APK**（`moe.low.arc_7.3.1c.apk`，Arcaea 7.3.1c，本地自备样本、绝不进入 Git），确立本阶段核心攻坚目标：打破“仅能迁移几十兆计算器”的能力局限，面向复杂商业大包与现代非计算器应用构建全面的双模式迁移工程。

为在保持 **严格模式诚实失闭（fail-closed）** 的同时突破 100 MiB / 单 DEX / `.so` 工程断崖，并把外部真实可运行案例拓展到**非计算器、现代 Android 15 游戏品类**，本轮在分支 `feat/comprehensive-migration-engine` 完成了两大核心升级与浏览器操作台改造。

## 2. 阶段一：纯 Python GB 级深度二进制分析与全面分层迁移脚手架

1. **纯 Python 三大底层二进制分析模块（零外部工具依赖，支持流式多 GB APK）**：
   - `src/hongqian/axml.py`：直接解码二进制 AXML `AndroidManifest.xml`（UTF-8/UTF-16 字符串池、资源 ID 映射、命名空间、权限、`glEsVersion`、SDK 版本、Activity/Launcher/`launchMode`、Service/Receiver/Provider 与 meta-data）。
   - `src/hongqian/dex_analysis.py`：直接解析全部 `classes*.dex`，通过 `derive_app_prefixes(package, launcher_activities)` 准确处理 `applicationId != Java 命名空间`（如 `moe.low.arc` vs `low.moe.*`），自动区分应用业务类与 27 类第三方 SDK 簇（AndroidX、Kotlin、GMS、Firebase、Cocos2d-x、FMOD、Billing 等），并映射 28 项 Android→HarmonyOS API 子系统。
   - `src/hongqian/elf_analysis.py`：纯 Python 解析 ELF32/ELF64 `.so` 动态库，提取 `DT_NEEDED`/`SONAME`/`RUNPATH`、`.dynsym` 导出、`JNI_OnLoad`/`android_main`、反修饰 `Java_*` JNI 桥接符号、15 种原生引擎指纹与 20 项 Android→HarmonyOS NDK 依赖对照矩阵。
2. **深度预检与全面分层脚手架 (`inspect --deep` / `convert --mode hybrid`)**：
   - `src/hongqian/inspection.py`：新增 `deep=True` 流式分析分支，默认 `deep=False` 保持 100% 向后兼容。
   - `src/hongqian/hybrid.py`：当 APK 超出严格子集时自动生成可编译的鸿蒙 Stage-Model ArkTS 多页导航工程（含 `HqAuditData.ets`、`Index.ets` 四标签交互看板、`Page_<Activity>.ets` 路由页、`system_grant` 安全权限映射）与 NDK 桥接目录（`entry/src/main/cpp/{CMakeLists.txt, hq_ndk_bridge_stub.cpp, NDK_PORTING_PLAN.md}`），并显式标注 `migration_mode: "hybrid_scaffold"`、`strict_equivalence_verified: false`；修复 `--fast-hash` 诚实性（跳过哈希时写 `null` 与 `skipped_by_flag`，绝不伪造替代哈希）。
3. **2.06 GB 商业包 Arcaea 7.3.1c 端到端实测**：
   - 深度分析：`artifacts/comprehensive-20261203/arcaea-deep-inspect-v1`（退出码 `0`，~8 秒含真实 2.06 GB SHA-256 `93ec16cac536f484ecc37f810d3d95a74976f7f3fc0bdd43d37a04ef84687acc`）：解出 12 Activity（入口 `low.moe.AppActivity`）、12 Service、5 Receiver、4 Provider、20 权限、`GLES 0x20000`、2 DEX / 16,175 类（43 业务 vs 14,405 库）、16 `.so`（`arm64-v8a`/`armeabi-v7a`）、**122 个 `Java_*` JNI 钩子**、4 原生引擎（Cocos2d-x、FMOD、Crashlytics、DataStore）。
   - 全哈希生成与真机工具链构建：`artifacts/comprehensive-20261203/arcaea-hybrid-convert-v2`（退出码 `0`）+ `arcaea-hybrid-build-v2`（退出码 `0`），DevEco Hvigor 6.26.9 编译出未签名 HAP（`140,288` 字节，SHA-256 `bf9c2858ea5f32064006ed8fd172aaeb4da338e33cbdd47f54b7618bbbe7347c`，`105,876` 字节 Ark 字节码，包名 `org.hongqian.hybrid.p93ec16cac536`）。
   - OpenHarmony-7.0.0.105 模拟器实测（`D:\HarmonyTools\evaluation\20261203\emulator-comprehensive-v1\arcaea_731c_hybrid`）：免签安装、启动看板、核验 Overview/NDK/Routes Tab 切换与 `Page_FacebookActivity` 次级路由跳转，4 份布局与 4 张 `1320×2232` PNG 全部实测核验。

## 3. 阶段二：第 5 个真实外部开源 APK — 现代 Android 15 非计算器可玩游戏（Block'Buster 1.6）

1. **选型、签名核验与基线失败冻结**：
   - 官方 F-Droid Main 签名包 `org.asafonov.blockbuster_12.apk`（`194,037` 字节，MIT，`versionCode=12`，`versionName="1.6"`，`minSdk=29`，`targetSdk=35`，SHA-256 `26d763ba7360fe0b4bde3e571b7bd92d8a2a05e695f5835e12421e38cfc204d1`，上游 `https://github.com/asafonov/blockbuster.apk`，逐字 MIT 许可保存于 `fixtures/external/blockbuster_16/UPSTREAM-LICENSE.txt`）。
   - 签名验证：`artifacts/comprehensive-20261203/blockbuster-signature`（`apksigner verify` 退出码 `0`，证书 SHA-256 `35d29b4e4393e3ddc7de17168da642177097529469396f9ef9d26ea7e620bfbd`）。
   - 未改代码首次失败（原位保留）：`artifacts/comprehensive-20261203/blockbuster-convert-v1`（退出码 `2`，阻塞 `"Activity screenOrientation requires lifecycle migration"`）。
2. **通用受限 `@kit.ArkWeb` + `rawfile/` + `screenOrientation` 实现**：
   - `helper_classes.py`：新增 `BoundedWebViewClientHelper`（仅允许空构造与纯委托 `shouldOverrideUrlLoading`，拒绝任意自定义拦截且未引用类强制阻塞）。
   - `semantics.py` / `frontend.py` / `codegen.py` / `cli.py`：新增 `webview` 控件、`rawfile_assets` SHA-256 清单校验打包（≤500 文件 / ≤50 MiB / 禁止 `.so`/`.dex`/`.apk`/`.jar`）、`WebSettings`、`onBackPressed()`（`canGoBack`/`goBack`/`super.onBackPressed` → `accessBackward`/`backward`/`return false`）、静态 `android:screenOrientation` → `module.json5` `orientation`、通用 JADX 临时控件局部变量复制与真 PNG 图标提取。
   - **失闭对照实测**：同作者另一现代 WebView 游戏 **Accelerrace 1.6**（`org.asafonov.accelerace_12.apk`，含 `MyWebChromeClient` 与陀螺仪 `SensorManager`）在严格模式退出码 `2` 诚实阻塞（`artifacts/comprehensive-20261203/accelerace-strict-v1`），在 `--mode hybrid` 退出码 `0` 生成分层工程（`artifacts/comprehensive-20261203/accelerace-hybrid-v1`）。
3. **Block'Buster 1.6 真实编译与 OpenHarmony-7.0.0.105 横屏可玩实测**：
   - `artifacts/comprehensive-20261203/blockbuster-convert-v2`（退出码 `0`，带 `WEBVIEW_EMBEDDED_RUNTIME` 警告）+ `blockbuster-build-v2`（退出码 `0`）：编译出未签名 HAP（`336,184` 字节，SHA-256 `8ec1df67e9616d4fa203345a152c2c03229fe9358531a6f34b101eb9f6bda181`，包名 `org.hongqian.migrated.p26d763ba7360`，`12,228` 字节 Ark 字节码，9 份 `rawfile` 资源全部 SHA-256 核验通过）。
   - OpenHarmony-7.0.0.105 模拟器实测（`D:\HarmonyTools\evaluation\20261203\emulator-comprehensive-v1\blockbuster_16`）：免签安装、横屏（`2232×1320`）渲染标题页（自定义 TTF 字体 + 音效开关 + 场地大小 + Start 按钮）、点击 Start 进入实时打砖块对局（实测截图 `Score: 56`、砖块击碎、道具提示 `"Your width has changed"`）、滑动挡板后进入结算页（`You Lost :(`、`New High Score: 58`、`Games won: 0/1` 验证 DOM Storage 写入生效），系统返回键正常退出返回桌面。

## 4. 阶段三：浏览器操作台双模式大包升级与全量回归测试

- 升级 `scripts/workbench.py`、`scripts/workbench_jobs.py`、`scripts/verify_apk_case.py`（4 MiB 流式哈希 + 支持 `migration-audit.json` 构建校验）与 `scripts/workbench_ui/{index.html, app.css, app.js}`：新增 `Strict`/`Hybrid` 模式切换、`/api/runs/local` 本机大包直导（突破 100 MiB 上传限制且不拷贝原包）、AXML/MultiDEX/ELF 深度二进制卡片及新诊断码中文说明；`node --check scripts/workbench_ui/app.js` 退出码 `0`。
- 新增 `tests/test_comprehensive_engine.py`（14 项测试，含合成 AXML/DEX/ELF64 解析、Hybrid 哈希诚实性、WebView 9 项失闭测试与 Workbench `/api/runs/local` HTTP 边界测试）。
- 全套测试 `artifacts/comprehensive-20261203/pytest-v1`：**`370 passed in 51.71s`**（启用全部 3 份自建 DEX 回归 APK）；历史主机对照 `artifacts/comprehensive-20261203/legacy-host-v1`：**7/7 passed**。

## 5. 诚实边界声明

- `signing`、`android_device_behavior`、`physical_harmony_device_behavior`、`device_behavior_comparison` 仍全部如实标记为 `not_run`。
- `hybrid_scaffold` 明确标注 `strict_equivalence_verified: false`，不宣称对闭源 C++ `.so` 或 GMS/Firebase 提供无源码等价运行实现。
- 第三方商业包（Arcaea 7.3.1c）及外部开源 APK 均不进入 Git 仓库与零 APK 证据归档包。
