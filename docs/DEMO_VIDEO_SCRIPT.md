# 鸿迁（HongQian）参赛演示视频分镜与口播脚本（约 5 分钟）

> **用途**：2026 全国大学生计算机系统能力大赛 · 操作系统设计赛华东区域赛 · 鸿蒙操作系统专项赛必交演示视频（链接需填入根目录 `README.md`）。  
> **队伍**：扬州大学 · `T2026111179912922` · 努力成为旮旯给木高手  
> **录屏工具建议**：OBS Studio（免费无水印，1920×1080 / 30fps / MP4）或 Windows 自带录屏，录完上传至 B 站（可设为公开或“仅通过链接可见”）并将直链写入 `README.md`。

---

## 录前 2 分钟准备（避免录屏卡顿或穿帮）
1. 双击根目录 **`启动鸿蒙模拟器.cmd`**，等黑框提示 `鸿蒙模拟器已就绪并连接 HDC：127.0.0.1:10001`，在弹出的手机窗口上滑解锁到桌面，放到屏幕右侧。
2. 双击根目录 **`启动鸿迁操作台.cmd`**，浏览器自动打开 `http://127.0.0.1:8766/`，放到屏幕左侧（左浏览器 + 右模拟器并排同框，视觉效果最佳！）。
3. 确认操作台左侧历史列表里已准备好 3 个展示对象（提前跑过一次 `构建 HAP` 即可，录屏时直接点击「在模拟器启动」，省去等编译的冷场时间）：
   - `org.asafonov.blockbuster_12.apk`（Strict 严格直译可玩游戏）
   - `moe.low.arc_7.3.1c.apk`（Hybrid + Route A 新版构建，含 `libhq_native_bridge.so`）
   - `fossify-calculator-1.4.0.apk` 或 `unsupported_service.apk`（Strict 失闭阻塞负例）

---

## 逐段分镜与口播台词（总长约 5 分 00 秒）

| 时间段 | 屏幕画面与实操动作 | 口播要点（可直接照读） |
| :---: | :--- | :--- |
| **0:00 – 0:35** | 展示 PPT 封面页（扬州大学 / `T2026111179912922` / 鸿迁）→ 切到架构图页 | “各位评委老师好，我们是扬州大学‘努力成为旮旯给木高手’队，参赛作品是 **鸿迁（HongQian）**——一个仅需 Android APK 输入的双模式原生鸿蒙迁移与操作系统运行时契约重构平台。我们的核心出发点是解决纯血鸿蒙生态的两个底层痛点：第一，纯 API 翻译解决不了进程冻结、Binder IPC、Bionic 与 musl ABI 等操作系统运行时契约断裂；第二，卓易通这类容器/虚拟机方案虽然能跑闭源包，但多层跨容器跳转带来了严重的触控和音频延迟。” |
| **0:35 – 1:40** | 切到左浏览器操作台 + 右鸿蒙模拟器并排画面。点击左侧 **`org.asafonov.blockbuster_12.apk`** → 展示 5 阶段全绿 + `严格等价模式 (Strict)` → 点击右上角 **「在模拟器启动」** → 在右侧横屏模拟器里用鼠标亲手打几下砖块得分 | “首先看 **Strict 严格等价直译模式**。鸿迁转换器绝不读取任何 Android 源码，也不按包名套模板。这里展示的是 F-Droid 官方签名的现代 Android 15 开源游戏 **Block'Buster 1.6**。鸿迁自动将它的本地 `WebView`、9 份离线游戏资源、`onBackPressed` 和横屏声明转译为原生鸿蒙 `@kit.ArkWeb` + SHA-256 校验的 `rawfile` 资源包。大家看右侧鸿蒙模拟器，点下启动后直接以横屏原生态运行，鼠标操作流畅击球得分，无任何安卓容器。” |
| **1:40 – 2:20** | 在操作台切换点击 **`unsupported_service.apk`** 或 **`fossify-calculator-1.4.0.apk`**，展示红色/橙色中文诊断提示 | “同时，鸿迁坚持**失闭（Fail-Closed）诚信原则**。当 Strict 模式遇到含后台 `Service` 或 Android JNI 原生库的 APK 时，系统会立刻阻断并给出精确的中文原因与改造建议，绝不静默丢代码或伪造‘等价迁移’。截至目前，Strict 模式已累计打通 Power Calculator、ND Filter 持久化、Rule of Three 响应式表单、anDOF 三页多 Activity 与 Block'Buster 游戏共 **5 个真实外部开源 APK** 的端到端模拟器验收。” |
| **2:20 – 3:35** | 在操作台切到最新 Route A 构建的 **`moe.low.arc_7.3.1c.apk`**（2.06 GiB），展示深度剖析卡片（16 `.so` / 88 ABI 符号 / 7 Bionic 符号 / 已编入 HAP 原生 `.so`）→ 点击 **「在模拟器启动」** → 在手机上点 **`Contracts`** 标签、点 **`NDK`** 标签 | “面对 2 GB 级含闭源 `.so` 的商业包——比如这份 2.06 GiB 的商业 3D 音游——鸿迁的 **Hybrid + Route A 模式** 绝不假装等价移植，而是用纯 Python 流式剖析器数秒拆解出 2 个 DEX 16,175 个类、16 个 `.so` 的 1,854 条未定义导入符号，精准揪出 `__errno`、`__sF`、`__system_property_get` 等 Bionic 与 musl ABI 断裂符号，并在手机 **`Contracts`** 面板里给出 6 大操作系统运行时契约重构方案，例如将后台保活 Service 映射为 `@kit.BackgroundTasksKit` 与 `@kit.PushKit` 统一推送。” |
| **3:35 – 4:30** | 在模拟器里点击顶部绿色按钮 **`Open Native C++ XComponent + OHAudio Probe`** → 用鼠标在黑色 4 轨 OpenGL ES 3.0 区域连续点击 5–6 次（展示光环实时跟随 + 清脆脉冲音 + 下方毫秒延迟数字跳动）→ 点一次 **`OHAudio FAST Ping`** | “最关键的是，鸿迁不仅停留在纸面分析，还通过 Hvigor 调用 HarmonyOS LLVM 和 CMake，把 **C++17 原生低延迟直通桥 `libhq_native_bridge.so`**（同时含 `arm64-v8a` 和 `x86_64` 双架构）真正编进了这个 HAP。大家看这个页面：`OH_NativeXComponent` 直接绑定了 `Mali-G77` OpenGL ES 3.0 渲染表面，触控回调在 C++ 内部零容器 IPC 直接绘帧并无锁触发 `OHAudio` 48kHz 原生音频，下方实时显示实测的 **Touch 到 GLES3 呈帧延迟仅约 1–2 毫秒**（实测 Last 0.95 ms、P50 2.21 ms），直观证明原生直通通路如何打破容器延迟隔阂。” |
| **4:30 – 5:00** | 切到终端或 GitHub CI 绿灯页面 + `docs/DESIGN_DOCUMENT.md` 与 `docs/OS_TEACHING_LAB_GUIDE.md` | “最后汇报工程规范与测试：项目全套 **372+ 项自动化测试** 与 GitHub Windows CI 全部绿灯通过，保留全部 40+ 次真实 Git 提交记录与故障排查留痕；同时配套编写了 4 个面向高校《操作系统》课程的上机实验指导书，并严格遵循赛事诚信规范完整披露了第三方开源引用与 AI 辅助工具记录。谢谢各位评委！” |
