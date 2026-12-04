# 鸿迁（HongQian）—— 面向原生鸿蒙的双模式 APK 迁移与操作系统运行时契约重构平台

> **2026 全国大学生计算机系统能力大赛 · 操作系统设计赛华东区域赛 · 鸿蒙操作系统专项赛 — 系统设计实现文档**

| 参赛信息项 | 内容 |
| :--- | :--- |
| **参赛高校** | 扬州大学 |
| **队伍 ID** | `T2026111179912922` |
| **队伍名称** | 努力成为旮旯给木高手 |
| **赛题赛道** | 鸿蒙操作系统专项赛（系统级应用工具 / 跨系统移植方向） |
| **项目名称** | 鸿迁（HongQian） |
| **官方 GitLab 仓库** | `扬州大学-T2026111179912922-努力成为旮旯给木高手-鸿迁-project3331748`（Project ID: `47079`） |
| **源码开源协议** | Apache-2.0（见根目录 `LICENSE` 与 `NOTICE`） |
| **文档开源协议** | CC-BY-SA 4.0（见 `docs/LICENSE.md`） |
| **演示视频链接** | `[待填入 B 站/公开演示视频链接，同步更新于根目录 README.md]` |

---

## 目录

1. [问题定义、立项背景与同类方案对比](#1-问题定义立项背景与同类方案对比)
2. [系统总体架构与工程开发流程](#2-系统总体架构与工程开发流程)
3. [核心实现重点与技术创新点](#3-核心实现重点与核心技术创新点)
4. [功能与性能测试验收（全实证数据）](#4-功能与性能测试验收全实证数据)
5. [操作系统教学价值与课程实验设计](#5-操作系统教学价值与课程实验设计)
6. [第三方代码、工具与文档引用声明](#6-第三方代码工具与文档引用声明)
7. [学术诚信与 AI 辅助工具使用说明](#7-学术诚信与-ai-辅助工具使用说明)

---

## 1. 问题定义、立项背景与同类方案对比

### 1.1 问题背景：纯血鸿蒙生态下的“迁移延迟困境”
随着 HarmonyOS NEXT（基于 OpenHarmony 底座）彻底剥离 AOSP 代码与安卓虚拟机，大量存量 Android 应用面临向原生鸿蒙（`.hap` / Stage 模型 / ArkTS / HarmonyOS NDK）迁移的现实挑战。当前生态中的探索主要暴露出两类深层操作系统矛盾：

1. **为什么“纯 API 翻译”远远不够？—— 操作系统运行时契约断裂**
   仅仅把 `Activity` 改名为 `UIAbility`、把 `SharedPreferences` 替换为 `preferences`，依然无法让真实复杂应用在鸿蒙上正常工作，因为应用依赖的是**整套操作系统运行时契约**，而非表层 API 名称：
   - **后台进程冻结契约**：Android 允许后台 `Service`、`WakeLock`、`AlarmManager` 与常驻长连接线程保活接收消息；纯血鸿蒙实施与 iOS 类似的后台冻结机制，常驻收消息线程一旦退后台就会被系统挂起，必须重构为 `@kit.PushKit` 统一推送与 `@kit.BackgroundTasksKit` 显式长时/延迟任务。
   - **进程模型与 IPC 契约**：Android 基于 Zygote 派生进程，依赖内核 Binder 事务、`BroadcastReceiver` 与 `ContentProvider`；鸿蒙 Stage 模型基于 AppSpawn、显式 `Want` 路由、`commonEventManager`、`DataShareExtensionAbility` 与 `@kit.IPCKit`。
   - **权限、安全沙盒与代码签名契约**：鸿蒙强制区分 `system_grant` 与需要动态授权及 `reason`/`usedScene` 声明的 `user_grant` 权限，同时商用系统的代码签名与 `W^X` 安全机制禁止普通应用进程动态映射未签名外部二进制执行。
   - **C 库与 ELF 符号级 ABI 契约（Bionic vs musl）**：Android NDK 原生库链接 Bionic `libc.so`（依赖 `__errno`、`__sF`、`__system_property_get`、`android_set_abort_message` 等专有符号）与 `libandroid.so`（`AAssetManager_*`、`ANativeWindow_*`）；OpenHarmony/HarmonyOS NDK 采用 **musl libc**（`__errno_location`）与 `libhilog_ndk.z.so` / `librawfile.z.so` / `libace_ndk.z.so`，二者二进制 ABI 不兼容。

2. **为什么容器/虚拟机方案（如卓易通）无法解决高实时应用的延迟？**
   隔离容器/轻量虚拟机虽能无源码运行闭源 Android 二进制，但使输入、图形与音频被迫跨越额外容器边界：
   - **触控路径**：鸿蒙原生 Input → 跨容器 IPC → Android `InputDispatcher` → `MotionEvent`；
   - **图形路径**：应用 OpenGL ES → 容器内 `SurfaceFlinger` → 帧缓冲二次合成 → 鸿蒙显示合成；
   - **音频路径**：`OpenSL ES` / `AAudio` / `FMOD` → `AudioFlinger` → 虚拟声卡重缓冲 → 鸿蒙音频渲染服务。
   在对毫秒级同步极端敏感的音游和实时交互场景中，这三段跨容器跳转叠加调度抖动会造成严重的触控延迟、断触与音画不同步。

### 1.2 静态迁移 vs 动态兼容：跨生态迁移的“不可能三角”
基于对操作系统虚拟化、动态二进制转译与静态编译重构的系统调研，我们将 Android → HarmonyOS 迁移路线归纳为如下四类对比：

| 对比维度 | 完整虚拟机/沙盒（如卓易通） | OS 级容器（如 Waydroid） | 用户态动态转译（如 Linux ATL + `bionic_translation`） | **静态原生 HAP 化（鸿迁 HongQian 双模式）** |
| :--- | :--- | :--- | :--- | :--- |
| **运行机制** | 独立虚拟化隔离运行完整 Android 栈 | 共享 Linux 内核，独立 Android 用户态栈 | 不开容器，运行期劫持 Bionic/ART 并转发宿主 | 编译期从 APK 解码/剖析，生成原生 ArkTS/ArkUI + C++17 NDK 工程并编译为 HAP |
| **能否无源码运行闭源 `.so` 游戏** | 能 | 能 | 早期 PoC 原型（仅少量轻量应用，商业大游戏不成熟） | **诚实边界**：闭源 `.so` 无法无源码等价运行；Strict 模式直译可迁移子集，Hybrid+Route A 生成契约重构与真编译 NDK 直通桥 |
| **触控/渲染/音频延迟** | 高（多层虚拟化与 IPC 合成开销） | 较高（跨容器 IPC 与二次合成） | 理论较低，但纯血鸿蒙应用态被代码签名/`W^X` 封锁 | **极低（零容器 IPC，直接走原生 ArkUI / `OH_NativeXComponent` + `OHAudio`）** |
| **合规与安全性** | 符合隔离审核，功耗内存高 | 需内核支持 Binder/Ashmem | 商用纯血鸿蒙应用态不可行 | **100% 原生 Stage HAP，符合纯血鸿蒙安全规范** |
| **与同类工具对比** | 过渡兼容产品，非原生改造 | 桌面 Linux 容器方案 | 欧盟 NLnet 资助的早期 Linux 研究原型 | 相比依赖上游源码的 CodeArts/HMOS Migrator，**鸿迁仅需 APK 输入**，并兼具失闭验证、GB 级 ELF 符号剖析与编译级 NDK 低延迟实证 |

**立项结论**：想要从根本上消除容器延迟、遵循鸿蒙后台冻结与安全契约，**原生 HAP 化改造**是唯一正途。因此，鸿迁采用 **“双模式（Strict 严格等价直译 + Hybrid/Route A OS 运行时契约重构与原生低延迟 NDK 直通）”** 架构，既保证小中型可迁移应用与离线游戏“真迁移、真能用、真验证”，又面向 2 GB+ 商业原生大包提供符号级 ABI 剖析、6 大 OS 契约重构与可编译运行的 `XComponent`/`OHAudio` 低延迟直通实证。

---

## 2. 系统总体架构与工程开发流程

### 2.1 系统总体架构

```mermaid
flowchart TB
    IN["输入：任意 Android APK\n（严格约束：转换器永不读取上游 Android 源码）"] --> PRE["流式 APK 预检与深度剖析\ninspection.py / axml.py / dex_analysis.py / elf_analysis.py"]

    PRE -->|"Strict 严格模式\n(单DEX / 0 .so / <=100 MiB)"| JADX["临时 JADX 反编译与资源解码\nfrontend.py + helper_classes.py + decimal_math.py"]
    JADX -->|"未知语法/API"| BLOCK["失闭阻塞（Exit 2）\n输出可执行中文诊断与精准定位"]
    JADX -->|"校验通过"| IR["类型化中间表示 IR\nsemantics.py（含宿主机确定性解释器）"]
    IR --> CODEGEN["原生 ArkTS/ArkUI 代码生成器\ncodegen.py（多页路由 / ArkData / ArkWeb rawfile）"]

    PRE -->|"Hybrid + Route A 模式\n(任意规模 2GB+ / MultiDEX / .so)"| CONTRACT["6 大 OS 运行时契约诊断引擎\nruntime_contracts.py"]
    PRE -->|"ELF .dynsym SHN_UNDEF"| ABI["符号级 Bionic -> musl ABI 剖析\nelf_analysis.py"]
    CONTRACT --> HYBRID["分层 Stage-Model 工程与契约桥生成\nhybrid.py（Background / IPC ArkTS 桥 + 路由看板）"]
    ABI --> NDK["HarmonyOS C++17 NDK 直通桥生成\nndk_bridge.py（CMake + NAPI + XComponent + OHAudio + Bionic Shim）"]
    NDK --> HYBRID

    CODEGEN --> BUILD["本机真实工具链构建\ntoolchain.py（ASCII 隔离副本 + OHPM + Hvigor + LLVM/CMake）"]
    HYBRID --> BUILD
    BUILD --> HAP["未签名原生 HAP\n（模块字节码 + ELF .so 魔数 + SHA-256 绑定校验）"]
    HAP --> EMU["本地鸿蒙模拟器实机闭环验证\nverify_apk_case.py / verify_route_a_ndk_emulator.py"]
    EMU --> WB["本地浏览器操作台 + 防篡改证据链\nscripts/workbench.py（127.0.0.1:8766）"]
```

### 2.2 核心代码模块与工程规模
截至 `v0.3-route-a-os-ndk-bridge`，仓库 `src/hongqian/` 包含 **18 个核心模块（共 `12,449` 行 Python/模板代码）**，`tests/` 包含 **27 个测试模块（共 `3,702` 行自动化测试代码）**，另含 `scripts/` 20 个工程、构建、验证与本地浏览器操作台脚本：

| 模块路径 | 核心职责 |
| :--- | :--- |
| `src/hongqian/cli.py` | 统一 CLI 入口：`doctor`、`inspect [--deep]`、`convert [--mode strict\|hybrid]`、`build`、`record-emulator` |
| `src/hongqian/inspection.py` | APK ZIP 安全体检（防路径穿越/重名/加密）、大小与组件边界检查、流式深度剖析编排 |
| `src/hongqian/axml.py` | 纯 Python Android 二进制 `AndroidManifest.xml`（AXML）解析器（不依赖 JADX 即可秒解 2 GB+ APK） |
| `src/hongqian/dex_analysis.py` | 纯 Python MultiDEX 解析器（类统计、业务/第三方库聚类、28+ Android→HarmonyOS API 映射） |
| `src/hongqian/elf_analysis.py` | 纯 Python ELF32/ELF64 `.so` 剖析器（`DT_NEEDED`、`Java_*` JNI 反修饰、15 种引擎指纹、**`.dynsym` 未定义导入符号 Bionic→musl 分类**） |
| `src/hongqian/runtime_contracts.py` | **Route A 核心**：6 大 OS 运行时契约诊断引擎、`RUNTIME_CONTRACTS.md` 生成器、ArkTS 后台冻结/IPC 契约桥生成器 |
| `src/hongqian/ndk_bridge.py` | **Route A 核心**：真实 HarmonyOS CMake + C++17 NAPI + `OH_NativeXComponent`（EGL/GLES3）+ `OHAudio` FAST + Bionic 垫片生成器 |
| `src/hongqian/hybrid.py` | Hybrid 分层工程编排器（12+ 页 Stage 路由、权限安全映射、契约看板、真实 NDK `externalNativeOptions` 挂载） |
| `src/hongqian/frontend.py` | Strict 模式受限前端：布局 XML、菜单、多 Activity `Intent`、生命周期、本地 `WebView`/`assets/` 与受限 Java AST 提取 |
| `src/hongqian/semantics.py` | 类型化 IR 校验器与宿主机确定性执行语义模型（支持 `int32`/`double`/`BigDecimal`/多页路由/持久化/受限 WebView 契约） |
| `src/hongqian/helper_classes.py` | 受限同包无状态纯辅助类、不可变值辅助类、共享有状态模型类与 `BoundedWebViewClientHelper` 通用提取 |
| `src/hongqian/decimal_math.py` | 与 JDK 21 / Node V8 逐位对齐的 `JavaBigDecimal`（`MathContext.DECIMAL64`）、US `DecimalFormat` 与 `float32` 运算 |
| `src/hongqian/codegen.py` | Strict 模式 ArkTS/ArkUI 代码生成器（`@kit.ArkData`、`@kit.ArkWeb` + SHA-256 `rawfile/`、多页 `router`、横竖屏锁定） |
| `src/hongqian/toolchain.py` | DevEco/Hvigor/OHPM 隔离构建器（自动规避中文路径）、HAP 字节码与 **编译态 `libs/*/*.so` ELF 魔数校验** |
| `scripts/workbench.py` & `workbench_jobs.py` & `workbench_ui/` | 本地回环浏览器操作台（`127.0.0.1:8766`，Strict/Hybrid 切换、2 GB+ 本机路径流式导入、单写者锁、自动 `hdc tconn`、产物下载） |
| `scripts/verify_apk_case.py` & `verify_route_a_ndk_emulator.py` | 基于真实 `hdc` 与 `uitest` 的自动化端上验证脚本（动态控件 bounds、冷重启持久化验证、原生 XComponent/OHAudio 延迟采集） |

### 2.3 迭代开发流程与过程留痕（40 次 Git 提交）
本项目自 **2026-11-01 至 2026-12-03** 持续迭代推进，全程遵循“需求冻结 → 失败基线留痕 → 通用实现 → 宿主机/CI 回归 → 真编译 HAP → 模拟器实机验证 → 独立审计”的软件工程闭环：
1. **阶段 1（11-01 ~ 11-02）**：建立核心 IR、失闭前端、ArkTS 生成器、Hvigor 隔离构建与 `HongQian_API26` 模拟器自动化验证，完成 4 个自建正例（17 状态）与 2 个独立 AI 封存盲测 APK（80 状态）。
2. **阶段 2（11-05 ~ 11-11）**：攻克首个真实外部开源 APK **Power Calculator 0.1**（44 组 / 264 状态）与真实 DEX 匿名监听器回归；建成首个本地图形化浏览器操作台并接入 GitHub Windows CI。
3. **阶段 3（12-02 ~ 12-03 上午）**：连续打通单页本地存储（**ND Filter 1.0**，13 次冷重启）、多页面显式 `Intent` 导航（`multipage-ledger.apk`）、响应式表单与高精度小数（**Rule of Three 1.0.1**，602 次 `enabled` 断言）、以及首个外部 3-Activity 多页面应用（**anDOF 1.3**，43 快照 / 340 文本 / 90 可见性断言）。
4. **阶段 4（12-03 下午）**：面向真实 2.06 GB 商业包与现代非计算器游戏完成综合引擎升级（`v0.2-comprehensive-baseline`）：上线纯 Python GB 级二进制剖析 + Hybrid 引擎，打通第 5 个真实外部开源 APK——现代 Android 15 可玩打砖块游戏 **Block'Buster 1.6**（`@kit.ArkWeb` + `rawfile/`）。
5. **阶段 5（12-03 晚，Route A 升级）**：打通 ELF `.dynsym` 符号级 Bionic→musl 剖析、6 大 OS 运行时契约重构引擎，以及真正由 HarmonyOS LLVM/CMake 编译入包的双架构 `libhq_native_bridge.so`（`OH_NativeXComponent` + GLES 3.0 + `OHAudio` FAST + Bionic 垫片），并在模拟器测出毫秒级零容器 IPC 响应（`v0.3-route-a-os-ndk-bridge`）。

---

## 3. 核心实现重点与核心技术创新点

### 3.1 创新点一：APK-Only 确定性中间表示与“失闭（Fail-Closed）”安全设计
- **严格隔离上游源码**：转换器只接收单个 `.apk` 文件路径，严禁读取原始 Android 工程源码，也严禁按包名套用人工重写模板。
- **确定性失闭边界**：在 Strict 模式下，任何未建模的 Android API、跨进程 `Service`、JNI 原生库、多 DEX、远程 WebView URL、`addJavascriptInterface` 或动态代码加载，都会在预检或前端阶段以确定退出码 `2` 阻塞，并给出精准的源码位置、原因与可执行中文迁移建议——杜绝“静默丢代码却声称迁移成功”的虚假迁移。

### 3.2 创新点二：从计算器到多页面应用与现代 Android 15 可玩游戏的通用能力覆盖
通过抽象通用前端与代码生成规则（而非特例硬编码），Strict 模式已稳定覆盖 5 类典型真实应用形态：
- **本地持久化与生命周期**：`SharedPreferences`（常量 store、`MODE_PRIVATE`、`Editor` 原子写）→ `@kit.ArkData` `preferences` + `flushSync()`；`onPause()` → `onPageHide()`、`onResume()` → `onPageShow()`。
- **多页面导航与共享有状态模型**：多 Activity 显式 `Intent` 传参、`finish()` / `KEYCODE_BACK` → `onBackPress()`、`startActivity`+`finish()` 融合 `router.replaceUrl`、共享有状态模型 `StatefulModelHelper` 与 `ListActivity`/`SeekBar`/`res/menu`。
- **响应式表单与数值精确性**：`TextWatcher`、`OnFocusChangeListener`、动态 `setEnabled`、`BigDecimal`/`MathContext.DECIMAL64` 与 US `DecimalFormat`。
- **受限本地离线 WebView 游戏与混合应用**：通用将本地 `file:///android_asset/` `WebView` + `BoundedWebViewClientHelper` + `onBackPressed()` + 静态 `android:screenOrientation` 映射为鸿蒙原生 `@kit.ArkWeb` `Web($rawfile(...))` + SHA-256 逐文件校验的 `resources/rawfile/` + `abilities[0].orientation`，同时对远程 URL、`JavascriptInterface` 与 `SensorManager` 失闭拦截（已通过 **Accelerrace 1.6** 负例验证）。

### 3.3 创新点三：纯 Python GB 级流式二进制解剖与 ELF `.dynsym` 符号级 ABI 诊断
为突破传统 JADX 在数百兆/GB 级商业 APK 上的内存爆炸瓶颈，鸿迁纯 Python 实现了 `axml.py`、`dex_analysis.py` 与 `elf_analysis.py`：
- **零解压流式扫描**：在 2.06 GiB 商业音游 APK 上数秒完成 Manifest、MultiDEX 类分离（自动通过 `derive_app_prefixes` 识别 `applicationId` 与真实业务包名不一致的情况）及全部 `.so` 解析；
- **`.dynsym` 未定义导入符号表剖析**：直接解析每个 `.so` 的 `st_shndx == 0`（`SHN_UNDEF`）符号（自动剥离 `@LIBC` 等版本后缀），将 Bionic libc 专有符号、Android NDK 窗口/输入/资源/音频/图形符号精确映射到 HarmonyOS NDK 目标库，直接揭示“为什么闭源 `.so` 无法在 musl 环境直接链接”。

### 3.4 创新点四：6 大 OS 运行时契约重构 + 真编译双架构低延迟 NDK 直通桥（Route A）
直击纯 API 翻译失效与容器方案高延迟两大痛点：
1. **6 大 OS 运行时契约自动审计与 ArkTS 契约桥生成**（`runtime_contracts.py`）：针对每个 APK 自动生成 `runtime-contracts.json`、`RUNTIME_CONTRACTS.md` 及可编译的 `BackgroundContractBridge.ets`（映射 `Service`/`WakeLock`/`FCM` → `@kit.BackgroundTasksKit` + `@kit.PushKit`）与 `IpcWantContractBridge.ets`（映射 `BroadcastReceiver`/`ContentProvider` → `Want` + `commonEventManager` + `DataShareExtensionAbility`）。
2. **真编译双架构 HarmonyOS C++17 NDK 桥（`libhq_native_bridge.so`）**（`ndk_bridge.py`）：
   - 自动在 `entry/build-profile.json5` 注入 `externalNativeOptions`（`abiFilters: ["arm64-v8a", "x86_64"]`），由 Hvigor 调用 HarmonyOS LLVM + CMake + Ninja 实打实编译出双架构 `.so` 并打入 HAP；
   - **`hq_bionic_shim.cpp`**：编译级实现 Bionic→musl/HarmonyOS NDK 适配垫片（`hq_bionic_errno`、`hq_android_log_print → OH_LOG_Print`、`hq_android_system_property_get`、`hq_android_set_abort_message`、`hq_pthread_gettid → SYS_gettid`）；
   - **`hq_native_bridge.cpp`**：通过 NAPI 将 `OH_NativeXComponent` 直接绑定到 EGL 1.4 + OpenGL ES 3.0 渲染上下文；触控与鼠标回调直接在 C++ 线程内完成 4 轨归一化坐标计算、无锁音频触发与 `glDrawArrays` + `eglSwapBuffers` 呈帧，以 `std::chrono::steady_clock` 纳秒级采集 **Touch → GLES3 Render** 延迟与 P50/P95/Max 分布；
   - **`hq_ohaudio_engine.cpp`**：调用 `libohaudio.so` 创建 48 kHz / 双声道 / S16LE / `AUDIOSTREAM_USAGE_GAME` / **`AUDIOSTREAM_LATENCY_MODE_FAST`** 音频渲染流，音频回调线程完全无锁，并调用 API 20 `OH_AudioRenderer_GetFastStatus` 如实报告底层是否进入硬件 FAST 通道。

### 3.5 创新点五：防篡改 SHA-256 证据绑定与本地浏览器操作台
- 每次操作（导入、预检、生成、打包工程 ZIP、构建 HAP、模拟器安装与可见窗口启动）均在独立目录落盘并校验输入 APK / 生成工程 / 输出 HAP 三重 SHA-256；
- `_validate_hap()` 逐项检验 `module.json`、`ets/modules.abc`（`PANDA\x00\x00\x00` 魔数）以及 `libs/*/*.so`（`\x7fELF` 魔数与哈希）；
- 本地回环浏览器操作台（`127.0.0.1:8766`，配套根目录一键脚本 `启动鸿迁操作台.cmd` 与 `启动鸿蒙模拟器.cmd`）强制同源与单写者锁保护，支持 2 GB+ 本机路径流式导入与自动 `hdc tconn`。

---

## 4. 功能与性能测试验收（全实证数据）

### 4.1 自动化测试与持续集成（本地 + GitHub Windows CI）
- **单元测试与失闭回归**：本地全套测试 **`372 passed, 3 skipped`**（启用全部 3 份自建真实 DEX 回归 APK 时达 `374+ passed`），覆盖 27 个测试文件；
- **独立宿主机语义对照**：`scripts/verify_host_semantics.py` **7/7 轨迹通过**（原始 `javac` 字节码配合窄 Android 替身 vs 生成 ArkTS 处理器逻辑 Node/V8 对照）；
- **远程 GitHub Actions Windows CI**：`v0.3-route-a-os-ndk-bridge` 对应 [PR #4](https://github.com/WaveUpperMan/HongQian/pull/4) 的 Windows CI `host-tests`（Run `47104520825` 与 `47104532707`）双绿通过。

### 4.2 真实外部开源 APK 端到端鸿蒙模拟器验收矩阵（5 正例 + 2 失闭负例对照）

所有外部样本均为 F-Droid 官方原版签名发行 APK（均经 `apksigner` 验签、未修改、不随 Git 分发），在修改转换器前先留存首次失败记录并独立冻结 JDK 21 预期，最终均经 DevEco Studio `26.0.0.865` / Hvigor `6.26.9` / HarmonyOS SDK `26.0.0.105` 编译出未签名 HAP 并在本地 **OpenHarmony 7.0.0.105（API 26 x86_64 模拟器 `HongQian_API26`）** 实机验收通过：

| 序号 | 真实外部开源 APK | 协议 / 来源 | 考察的核心迁移能力 | 端到端模拟器实测结果 |
| :---: | :--- | :--- | :--- | :--- |
| **#1** | **Power Calculator 0.1** | MIT / 上游开源 | `TableLayout`、Activity 点击接口、受限辅助类、`double` 与异常捕获 | **44 组 / 264 界面状态全部通过** |
| **#2** | **ND Filter 1.0** | Apache-2.0 / F-Droid Archive | `SharedPreferences` → `@kit.ArkData` 持久化、`onPause` → `onPageHide`、`NumberPicker`、`R.array` | **7 组 / 55 界面状态（含 12 次切后台 + 13 次 `aa force-stop` 冷重启读回）+ 825 网格 0 差异全部通过** |
| **#3** | **Rule of Three 1.0.1** | Apache-2.0 / F-Droid Archive | `GridLayout`、动态 `setEnabled`、`TextWatcher`、`OnFocusChangeListener`、`BigDecimal`/`DecimalFormat` | **5 组 / 43 界面状态 + 602 次 `enabled` 断言全部通过（407 条 HDC 命令）** |
| **#4** | **anDOF 1.3**（3 Activity） | GPL-3.0-only / F-Droid Archive | **首个外部多页面应用**（704 相机 / 41 镜头 `ListActivity`）、`SeekBar`、`res/menu`、`onBackPress`、共享有状态模型、`setVisibility` | **5 组多页面轨迹 / 43 状态 + 340 文本断言 + 90 可见性断言 + 3 次冷重启全部通过（43 份布局 & PNG 独立重验）** |
| **#5** | **Block'Buster 1.6**（Android 15, `targetSdk=35`） | MIT / F-Droid Main | **现代非计算器可玩打砖块游戏**：本地离线 `WebView` + 9 份 `assets/`（HTML/JS/CSS/TTF/PNG/MP3）→ `@kit.ArkWeb` + SHA-256 `rawfile/` + 横屏锁定 + 返回键 | **横屏（`2232×1320`）实测可玩对局通过**（`Score: 56` → `New High Score: 58`，DOM Storage 生效，返回键正常退出） |
| **负例 A** | **Fossify Calculator 1.4.0** | GPL-3.0 / F-Droid | 含 4 ABI 原生库（JNI）失闭验证 | Strict 预检正确阻塞（Exit 2，不生成假 HAP） |
| **负例 B** | **Accelerrace 1.6** | MIT / F-Droid Main | 含 `WebChromeClient` + `SensorManager` 失闭与双模式对照 | Strict 正确阻塞（Exit 2）；Hybrid 正常产出分层审计与工程（Exit 0） |

*注：另含 4 个基础自建正例（17 状态）、2 个独立 AI 封存盲测 APK（80 状态）及 3 个自建真实 DEX 回归（`listener-counter`、`storage-note`、`multipage-ledger`），均单列归档，不混计入外部真实应用。*

### 4.3 2.06 GiB 商业音游压力测试与 Route A 低延迟原生 NDK 实测
以本团队本地测试自备的 **2.06 GiB 商业 3D 音游 `moe.low.arc_7.3.1c.apk`（Arcaea 7.3.1c，SHA-256 `93ec16ca...`，绝不入库分发）** 作为极限复杂度压测样本，完整验收回执见 `records/2026-12-03/route-a-ndk-verification.json`：

1. **流式深度二进制与 ELF `.dynsym` 剖析**：
   - 解出 12 Activity / 12 Service / 5 Receiver / 4 Provider / 20 权限 / 2 DEX 16,175 类（43 业务类 vs 14,405 库类）/ 16 `.so` / 122 JNI 钩子 / 4 原生引擎（Cocos2d-x、FMOD、Crashlytics、DataStore）；
   - 扫描 **1,854 条 ELF 未定义导入符号**，精确归类 **88 个唯一 Android/Bionic 关键 ABI 符号**（含 7 个 Bionic 专有符号：`__errno`、`__sF`、`__system_property_get`、`android_set_abort_message`、`__android_log_print`、`__android_log_write`、`__android_log_buf_write`，16 次 `AAssetManager_*`，176 次 EGL/GLES，52 次 `AMedia*`，2 次 `FMOD_System_Create`）；
   - 自动检出 **6 大 OS 运行时契约断裂**（4 项 `critical` + 2 项 `high`）。
2. **真实 Hvigor + HarmonyOS LLVM/CMake 双架构编译实证**：
   - 编译输出未签名 HAP：`2,976,364` 字节（SHA-256 `9a8285d1...`），`harmony_build = passed_unsigned`；
   - HAP 内通过 ELF 魔数校验的双架构原生库：
     - `libs/arm64-v8a/libhq_native_bridge.so`（`107,064` B）+ `libc++_shared.so`（`1,262,504` B）
     - `libs/x86_64/libhq_native_bridge.so`（`106,904` B）+ `libc++_shared.so`（`1,294,904` B）
3. **OpenHarmony 7.0.0.105 模拟器实机延迟与原生通路实测**：
   - 运行时加载确认：`ABI Arch: x86_64 | Native TID: 3347`；`GLES Renderer: Mali-G77`；`Surface: READY (1224x630) | EGL: ACTIVE | Frames: 7`；
   - Bionic 垫片：`7 compiled C++ adapters | 88 ELF .dynsym ABI symbols audited`；
   - **6 次跨 4 轨道原生触控 → GLES 3.0 呈帧实测延迟**：
     - **Last：`0.95 ms`（`950 µs`）**
     - **P50：`2.21 ms`（`2,211 µs`）**
     - **P95 / Max：`8.90 ms`（`8,898 µs`）**
   - **`OHAudio` 原生音频流**：`Stream: RUNNING (48kHz S16LE) | Mode: NORMAL (requested FAST)`（诚实反映虚拟模拟器未提供硬件 FAST 管道，不夸大）。

### 4.4 诚实边界声明（严格区分已验与未验）
- `hybrid_scaffold` 模式明确标记 `strict_equivalence_verified: false`，**绝不宣称能无源码等价运行闭源商业游戏本体**；
- 本项目面向本地鸿蒙模拟器闭环验收，以下四项在所有报告与回执中均如实标注为 `not_run`：`signing`（开发者真机签名）、`android_device_behavior`（物理安卓机对照）、`physical_harmony_device_behavior`（物理鸿蒙真机）、`device_behavior_comparison`（双端物理真机对比）。

---

## 5. 操作系统教学价值与课程实验设计

本项目与高校《操作系统原理》《编译原理》《移动操作系统开发》课程高度契合，可作为跨操作系统架构对比与运行时契约分析的直观实验平台。我们专门编写了配套的 **[《基于鸿迁的鸿蒙操作系统迁移与运行时契约教学实验指导书》](OS_TEACHING_LAB_GUIDE.md)**，包含 **4 个可直接在课程上机复现的递进式 OS 实验**：

1. **实验一：二进制可执行容器解剖（APK / AXML / MultiDEX / ELF `.dynsym`）** — 理解操作系统如何加载程序清单、字节码与动态链接符号表；
2. **实验二：C 标准库 ABI 断裂与垫片机制（Android Bionic vs OpenHarmony musl）** — 通过分析真实 `.so` 的 `__errno`/`__sF` 未定义符号与 `hq_bionic_shim.cpp`，掌握 ELF 动态链接、符号重定位与 libc ABI 兼容原理；
3. **实验三：操作系统进程调度与 IPC 契约对比（Android 后台保活/Binder vs 鸿蒙进程冻结/PushKit/Want）** — 结合 `runtime-contracts.json` 与 `BackgroundContractBridge.ets`，理解现代移动 OS 节能冻结策略对应用架构的根本影响；
4. **实验四：跨层虚拟化延迟 vs 原生低延迟 I/O 通路实测（`OH_NativeXComponent` + GLES 3.0 + `OHAudio`）** — 通过实操编译并点击 4 轨 GLES3 表面、观察毫秒级渲染延迟分布，建立对渲染合成链、无锁音频线程与零容器 IPC 通路的系统级直觉。

---

## 6. 第三方代码、工具与文档引用声明

本作品核心分析引擎、语义模型、代码生成器、OS 契约分析器、C++17 NDK 桥接模板、测试套件及本地操作台均为本参赛队原创（按 Apache-2.0 开源）。遵循赛事《技术方案》第 1.2 条，集中声明所有外部工具、依赖库、官方文档与外部测试样本如下（外部工具与第三方 APK 均位于 `.gitignore` 忽略目录，不作为本队代码分发）：

| 名称 | 开源协议 / 许可 | 用途 | 上游出处 |
| :--- | :--- | :--- | :--- |
| **JADX 1.5.6** | Apache-2.0 | Strict 模式临时 APK 资源解码与 DEX 反编译（外部调用） | https://github.com/skylot/jadx |
| **javalang 0.13.0** / **six 1.17.0** | MIT | Python 侧 Java AST 解析依赖 | https://github.com/c2nes/javalang |
| **DevEco Studio / HarmonyOS SDK / Hvigor / OHPM / OpenHarmony NDK** | 华为官方许可 | 本机编译未签名 HAP 与本地模拟器运行验证 | https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/ |
| **Android Build Tools 36.0.0 / JDK 21** | Apache-2.0 / GPL-2.0+CE | 自建测试夹具编译、APK 签名核验、宿主机 Java 参考预期 | https://developer.android.com/tools/releases/build-tools |
| **Power Calculator 0.1** | MIT | 外部真实 APK 验证样本 #1（未分发 APK） | https://github.com/d-s-h/Power-Calculator |
| **ND Filter 1.0** | Apache-2.0 | 外部真实 APK 验证样本 #2（F-Droid Archive，未分发 APK） | https://github.com/nciric/NDFilter |
| **Rule of Three 1.0.1** | Apache-2.0 | 外部真实 APK 验证样本 #3（F-Droid Archive，未分发 APK） | https://github.com/jufickel/rdt |
| **anDOF 1.3** | GPL-3.0-only | 外部真实 3-Activity 多页面验证样本 #4（F-Droid Archive，未分发 APK） | https://sourceforge.net/p/andof/code |
| **Block'Buster 1.6** | MIT | 外部真实 Android 15 可玩游戏验证样本 #5（F-Droid Main，未分发 APK） | https://github.com/asafonov/blockbuster.apk |
| **Accelerrace 1.6** | MIT | 失闭拒绝与 Hybrid 分层对照样本（F-Droid Main，未分发 APK） | https://github.com/asafonov/accelerace.apk |
| **Arcaea 7.3.1c** | 商业闭源软件 | 2.06 GiB 本地压测输入（本团队本地测试自备，**绝未进入仓库或再分发**） | 团队本地测试样本 |
| **学术与技术参考** | 公开技术资料 | ArkCompiler、OpenHarmony UITest/bm、CodeArts Android 改造、HMOS Migrator（arXiv:2610.33197）、ATL / `libhybris` 调研 | 详见 `docs/references.md` |

---

## 7. 学术诚信与 AI 辅助工具使用说明

本参赛队严格遵守《2026 全国大学生计算机系统能力大赛操作系统设计赛华东区域赛章程》第八章关于学术诚信与 AI 辅助工具使用的全部规定，如实披露本项目开发全过程中的 AI 工具使用情况：

### 7.1 使用的 AI 工具与大模型
1. **OpenAI Codex（GPT 系列代码辅助工具）**：用于项目早期（2026-11-01 至 2026-11-11）的架构脚手架搭建、基础 IR/前端/代码生成、Power Calculator 0.1 适配与首版操作台实现；
2. **Google Antigravity（Gemini 4 辅助开发工具）**：用于 2026-12-02 至 2026-12-04 期间的本地存储、多页面、响应式表单、anDOF 1.3 外部多页面、GB 级二进制分析（AXML/MultiDEX/ELF）、Block'Buster 1.6 ArkWeb 迁移、Route A（OS 运行时契约 + 真编译 C++17 `XComponent`/`OHAudio`/Bionic Shim NDK 桥）以及参赛文档整理。

### 7.2 使用场景、产出与人工把关边界
- **主要使用场景**：代码模块实现与重构、HarmonyOS API 26 NDK 头文件核对与 C++17 桥接代码生成、单元测试编写、模拟器自动化调试与故障定位、设计文档与实验指导书撰写润色。
- **团队人工主导决策**：
  - 确定项目“APK-only 失闭严格迁移 + 诚实边界”的核心定位；
  - 提出“从操作系统运行时契约（后台冻结、IPC、Bionic/musl ABI）与消除容器延迟（卓易通高延迟痛点）出发做原生 HAP 化改造”的 Route A 核心技术路线；
  - 现场亲自体验浏览器操作台与本地鸿蒙模拟器窗口，指出启动脚本乱码、窗口可见性及功能边界等关键问题并驱动修复；
  - 审核所有测试结论、开源合规边界与最终提交材料，严禁 AI 伪造“无源码等价迁移商业大游戏”或“真机已验证”等失实声明。
- **全过程可追溯留痕**：
  - 完整保留全周期 Git 迭代提交历史与各阶段里程碑标签；
  - 分阶段详细 AI 工具名称、模型、使用场景、交互过程、中间失败保留与修复全记录保存在 **[`docs/ai-use-log.md`](ai-use-log.md)** 与 **`records/`** 目录中，并在本设计文档第 7 章与答辩 PPT 第 14 页集中披露，可供评委随时审计复查。
