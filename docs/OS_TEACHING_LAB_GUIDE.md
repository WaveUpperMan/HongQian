# 基于鸿迁（HongQian）的操作系统运行时契约与跨平台移植教学实验指导书

> **适用课程**：《操作系统原理》《移动操作系统架构与鸿蒙应用开发》《编译与系统软件综合实践》  
> **所属参赛作品**：2026 全国大学生计算机系统能力大赛 · 操作系统设计赛华东区域赛 · 鸿蒙操作系统专项赛 — **鸿迁（HongQian）**（扬州大学，`T2026111179912922`）  
> **文档许可**：CC-BY-SA 4.0

---

## 一、教学目标与操作系统知识点映射

传统操作系统实验常停留在单一 POSIX/xv6 教学内核内部，学生很少有机会直观对比**两大主流真实移动操作系统（Android / AOSP 与 HarmonyOS / OpenHarmony）**在进程调度、动态链接库 ABI、安全沙盒及 I/O 通路上的真实差异。

本实验指导书依托 **鸿迁（HongQian）** 的二进制剖析器、OS 运行时契约诊断引擎与原生 HarmonyOS NDK 低延迟桥，设计了 **4 个递进式上机实验**，帮助学生在真实工程环境中理解“为什么不能靠简单 API 替换完成跨操作系统迁移”：

| 实验编号 | 实验名称 | 对应的《操作系统》核心章节 | 核心观察指标 |
| :---: | :--- | :--- | :--- |
| **Lab 1** | 二进制容器与 ELF 动态符号表解剖 | 程序装载、ELF 格式、动态链接器 | AXML 清单、MultiDEX 类分布、ELF `DT_NEEDED` 与 `.dynsym` |
| **Lab 2** | Bionic libc 与 musl libc 符号级 ABI 断裂实验 | C 运行时库、系统调用封装、ABI 兼容性 | `__errno` vs `__errno_location`、`__sF`、Bionic 垫片编译 |
| **Lab 3** | 后台冻结与跨进程 IPC 契约迁移实验 | 进程状态转换、资源调度、IPC（Binder vs Want） | `Service`/`WakeLock` 冻结风险、`BackgroundTasksKit`/`PushKit` |
| **Lab 4** | 容器延迟 vs 零容器 IPC 原生图形与音频通路实测 | I/O 子系统、帧缓冲合成、实时音频调度与无锁同步 | `OH_NativeXComponent` + GLES 3.0 毫秒级渲染延迟、`OHAudio` 回调 |

---

## 二、实验前环境准备

1. **基础主机环境**（完成 Lab 1–Lab 3 仅需 Python 3.11+ 与本仓库，无需模拟器）：
   ```powershell
   .\.venv\Scripts\python.exe -m hongqian doctor
   .\.venv\Scripts\python.exe -m pytest tests/test_route_a_contracts_ndk.py -q
   ```
2. **鸿蒙编译与模拟器环境**（完成 Lab 4 需安装 DevEco Studio 与 HarmonyOS SDK / 模拟器，详见 `docs/toolchain.md`）：
   - 双击根目录 `启动鸿蒙模拟器.cmd` 启动 `HongQian_API26`（自动绑定 `127.0.0.1:10001` 并连接 HDC）；
   - 双击 `启动鸿迁操作台.cmd` 打开本地浏览器操作台 `http://127.0.0.1:8766/`。

---

## 三、实验一：二进制应用包与 ELF `.dynsym` 符号表解剖（2 学时）

### 1. 实验目的
- 掌握 Android APK（ZIP 容器）、二进制 `AndroidManifest.xml`（AXML）、DEX 字节码与 ELF32/ELF64 动态库的结构；
- 理解操作系统加载器如何通过 `DT_NEEDED` 与 `.dynsym` 未定义符号（`SHN_UNDEF`）解析动态依赖。

### 2. 实验原理
- 与源码不同，APK 中的 `AndroidManifest.xml` 是二进制压缩块（`RES_XML_TYPE` 字符串池 + 元素流）；
- `classes*.dex` 以 `string_ids` → `type_ids` → `class_defs` 索引存储全量类表；
- `lib/<abi>/*.so` 是标准 ELF 共享目标文件，`.dynamic` 节记录依赖库名（`DT_NEEDED`），`.dynsym` 节中 `st_shndx == 0` 的条目记录该 `.so` 期望由宿主动态链接器解析的外部导入符号。

### 3. 实验步骤
```powershell
# 1. 使用严格预检观察普通 APK 与含 JNI/MultiDEX APK 的差异
.\.venv\Scripts\python.exe -m hongqian inspect artifacts\apks\counter.apk --out output\lab1-strict

# 2. 使用深度流式剖析（纯 Python 解析 AXML/MultiDEX/ELF，不依赖 JADX）
#    可将 <sample.apk> 替换为任意合法开源或自建 APK（支持 2 GB+）
.\.venv\Scripts\python.exe -m hongqian inspect <sample.apk> --deep --out output\lab1-deep
```

### 4. 预期观测结果
- 查看 `output\lab1-deep\inspection.json` 与 `inspection.md`：
  - 核对 `manifest.activities` / `services` / `permissions`；
  - 核对 `dex_analysis.application_classes` 与 `library_clusters` 如何将业务类与 AndroidX/Kotlin/第三方 SDK 分离；
  - 核对 `elf_analysis.total_undefined_symbols` 与 `abi_contract_summary`。

### 5. 思考题
1. 为什么在 2 GB 商业 APK 上直接调用全量 Java 反编译器（JADX）容易 OOM，而基于 ZIP 中心目录的流式二进制解析可以在数秒内完成？
2. 当 APK 的 `applicationId` 与 Java 代码包名不一致时（如 `moe.low.arc` 与 `low.moe.*`），静态分析器如何避免把业务类误判为第三方库？请结合 `src/hongqian/dex_analysis.py` 中的 `derive_app_prefixes()` 说明。

---

## 四、实验二：Bionic libc 与 musl libc 符号级 ABI 断裂实验（2 学时）

### 1. 实验目的
- 理解“源码级 POSIX 兼容”与“二进制级 ABI 兼容”的本质区别；
- 动手观察 Android Bionic `.so` 在 HarmonyOS musl 环境中必然遇到的未定义符号断裂，并阅读/编译对应的 C++ 垫片适配层。

### 2. 实验原理
- Android 使用自研 **Bionic libc**，例如线程局部错误号宏 `errno` 展开为 `(*__errno())`，标准 I/O 表导出 `__sF`，日志走 `__android_log_print`，系统属性走 `__system_property_get`；
- OpenHarmony/HarmonyOS NDK 采用 **musl libc**，`errno` 展开为 `(*__errno_location())`，日志走 `libhilog_ndk.z.so` 的 `OH_LOG_Print`，资源读取走 `librawfile.z.so` 的 `OH_ResourceManager_OpenRawFile`。
- 即使函数在 C 源码里看起来都叫 `errno`，编译后的 ELF 二进制符号名和结构体内存布局完全不同，因此无法直接 `dlopen` 跨系统链接。

### 3. 实验步骤
```powershell
# 1. 运行内置 ELF 符号级 ABI 单测，查看构造的含 SHN_UNDEF 符号的 ELF64 剖析过程
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pytest tests/test_route_a_contracts_ndk.py -k test_elf_symbol_level_abi_classification -v

# 2. 对含 .so 的 APK 执行 Hybrid 模式生成，检视自动生成的 Bionic 垫片与 NDK 迁移计划
.\.venv\Scripts\python.exe -m hongqian convert <native_sample.apk> --mode hybrid --out output\lab2-hybrid
```
打开生成的以下文件进行对照阅读：
- `output\lab2-hybrid\harmony\entry\src\main\cpp\NDK_PORTING_PLAN.md`（查看 `.dynsym` 导入符号表）
- `output\lab2-hybrid\harmony\entry\src\main\cpp\hq_bionic_shim.h` 与 `hq_bionic_shim.cpp`（查看 `hq_bionic_errno`、`hq_android_log_print`、`hq_pthread_gettid` 如何桥接到 musl 与 HiLog）。

### 4. 思考题
1. 为什么给符号表加一层 `libbionic_shim.so` 只能解决链接期部分 C 库符号缺失，而仍然无法在商用纯血鸿蒙真机上直接运行闭源 Android `.so`？（提示：从 CPU 指令集、TLS 布局、代码签名与 `W^X` 安全策略以及反向 JNI 依赖链四个角度回答。）
2. 阅读 `src/hongqian/elf_analysis.py` 中的 `_classify_undefined_symbol()`，说明为何需要剥离 `@LIBC` 版本后缀，以及为何对 `"gl"` 前缀需要检查下一个字符为大写字母。

---

## 五、实验三：操作系统进程冻结与跨组件 IPC 契约迁移实验（2 学时）

### 1. 实验目的
- 对比 Android 后台保活/Binder IPC 模型与 HarmonyOS 后台冻结/Unified Push/Stage `Want` 模型；
- 理解为什么仅做表层 API 翻译会导致即时通讯类应用“后台收不到消息”。

### 2. 实验步骤
```powershell
# 1. 运行 OS 运行时契约诊断单测，观察含 Service/WakeLock/Boot/FCM/Binder 的 6 大契约分级
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pytest tests/test_route_a_contracts_ndk.py -k test_os_runtime_contracts -v

# 2. 查看 Hybrid 转换生成的 OS 契约报告与 ArkTS 契约桥代码
Get-Content output\lab2-hybrid\RUNTIME_CONTRACTS.md
Get-Content output\lab2-hybrid\harmony\entry\src\main\ets\contracts\BackgroundContractBridge.ets
Get-Content output\lab2-hybrid\harmony\entry\src\main\ets\contracts\IpcWantContractBridge.ets
```

### 3. 对比观察与思考题
1. 结合微信等 IM 应用场景，说明为何 Android 的后台长连接 `Service` 直接搬到纯血鸿蒙后会出现消息丢失，以及 `@kit.PushKit` 统一推送如何协同操作系统电源管理解决该问题。
2. 对比 Android `ContentProvider` + `BroadcastReceiver` 与 HarmonyOS `DataShareExtensionAbility` + `commonEventManager` 在安全隔离粒度上的异同。

---

## 六、实验四：消除容器延迟 —— `OH_NativeXComponent` + GLES 3.0 + `OHAudio` 零容器 IPC 实测（2 学时）

### 1. 实验目的
- 亲手通过 Hvigor + HarmonyOS LLVM/CMake 编译双架构原生动态库 `libhq_native_bridge.so`（`arm64-v8a` 与 `x86_64`）；
- 在本地鸿蒙模拟器上实测零容器 IPC 的原生触控→OpenGL ES 3.0 呈帧微秒级延迟，以及 `OHAudio` 无锁实时音频回调机制。

### 2. 实验步骤
```powershell
# 1. 编译含真 C++17 NDK 桥接层的未签名 HAP（自动启用 externalNativeOptions）
.\.venv\Scripts\python.exe -m hongqian build output\lab2-hybrid\harmony

# 2. 核查 build-result.json 中的 compiled_native_libs，确认 arm64-v8a 与 x86_64 .so 均已编入 HAP
# 3. 启动本地模拟器（双击根目录「启动鸿蒙模拟器.cmd」）后，运行自动化实机验证脚本：
.\.venv\Scripts\python.exe scripts\verify_route_a_ndk_emulator.py output\lab2-hybrid\harmony --out D:\HarmonyTools\evidence\lab4-verify
```

### 3. 预期观测结果（参考实测基准）
- 构建日志与 `build-result.json` 显示 `harmony_build: "passed_unsigned"`，HAP 内含通过 `\x7fELF` 魔数校验的 `libs/arm64-v8a/libhq_native_bridge.so` 与 `libs/x86_64/libhq_native_bridge.so`；
- 在模拟器点击 `Open Native C++ XComponent + OHAudio Probe` 后，触摸 4 条黑色 OpenGL ES 3.0 轨道：
  - 每次点击在落点处实时绘出光环并触发无锁 `OHAudio` 对应音轨脉冲；
  - 实时遥测面板显示 `GLES Renderer`、`Surface READY`、`Direct Native Touches`、`Last / P50 / P95 / Max (ms / us)`（在 OpenHarmony 7.0.0.105 模拟器实测可达约 **Last `0.95 ms` / P50 `2.21 ms`**）及 `OHAudio` 渲染流状态。

### 4. 思考题
1. 阅读 `src/hongqian/ndk_bridge.py` 中 `hq_ohaudio_engine.cpp` 的 `TriggerPing()` 与 `FillAudioBuffer()`，解释为何实时音频回调线程绝对禁止加锁（`std::mutex`）或动态分配堆内存，以及 `std::atomic` 如何避免优先级反转与爆音（Audio Dropouts）。
2. 在本地 x86_64 模拟器中，为何 `OH_AudioRenderer_GetFastStatus()` 返回 `NORMAL`（尽管代码请求了 `AUDIOSTREAM_LATENCY_MODE_FAST`）？在搭载真实音频 DSP 的 ARM64 鸿蒙真机上两者会有何差异？

---

## 七、课程实验评分建议（供授课教师参考）
- **环境搭建与二进制剖析（25%）**：能独立完成 Lab 1 并准确区分业务类、库类与 ELF 导入符号；
- **OS 契约分析报告（25%）**：能结合 Lab 2–3 说明 Bionic/musl 差异与进程冻结对架构设计的影响；
- **NDK 编译与低延迟实测（30%）**：成功编译双架构 HAP、在模拟器上采集不少于 10 次原生触控延迟分布并完成分析；
- **工程诚实与扩展思考（20%）**：能严格区分宿主机/模拟器/真机验收边界，并尝试在 `hq_native_bridge.cpp` 中扩展一个自定义 GLSL 着色器或音频波形参数。
