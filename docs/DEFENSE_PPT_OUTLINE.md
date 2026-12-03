# 鸿迁（HongQian）决赛答辩 PPT 逐页大纲与讲稿（15 页）

> 配套可编辑 PPT 文件：[`docs/HongQian-Defense-Slides.pptx`](HongQian-Defense-Slides.pptx)  
> 参赛队：扬州大学 · `T2026111179912922` · 努力成为旮旯给木高手 · 鸿蒙操作系统专项赛

1. **P1 封面页**：项目名称《鸿迁（HongQian）》、副标题、高校（扬州大学）、队伍 ID（`T2026111179912922`）、队伍名（努力成为旮旯给木高手）、赛道（鸿蒙操作系统专项赛）。
2. **P2 痛点洞察：为什么“纯 API 翻译”行不通？**：微信式后台常驻 vs 鸿蒙进程冻结与统一推送；Binder/Zygote vs Stage/Want；Bionic libc vs musl libc ABI 断裂。
3. **P3 行业对比与“不可能三角”**：完整虚拟机（卓易通高延迟）vs OS 容器（Waydroid）vs 用户态动态转译（ATL/libhybris 早期原型 + 纯血鸿蒙 W^X/签名封锁）vs **原生 HAP 化（鸿迁双模式）**。
4. **P4 系统总体架构**：APK-Only 输入 → Strict 失闭确定性直译 + Hybrid/Route A 6 大 OS 契约重构与真编译 NDK 低延迟桥 → 本地浏览器操作台与防篡改证据链。
5. **P5 创新点一：Strict 失闭确定性迁移引擎**：不读源码、不按包名套模板；跨页面路由、ArkData 冷重启持久化、响应式表单 BigDecimal、离线 `@kit.ArkWeb` + SHA-256 `rawfile/`。
6. **P6 5 个真实外部开源 APK 端到端实测总表**：Power Calculator 0.1（264 状态）、ND Filter 1.0（13 次冷重启）、Rule of Three 1.0.1（602 enabled 断言）、anDOF 1.3（3-Activity 43 快照）、Block'Buster 1.6（Android 15 横屏可玩游戏）+ 2 个失闭负例。
7. **P7 实机展示：现代 Android 15 游戏 Block'Buster 1.6 原生迁移**：展示端上运行效果与失闭边界对比（Accelerrace 1.6）。
8. **P8 创新点二：纯 Python GB 级剖析与 ELF `.dynsym` 符号级 ABI 诊断**：2.06 GiB Arcaea 压测实证（16 `.so` / 1,854 未定义符号 → 88 个唯一 ABI 符号，7 个 Bionic 专有符号 `__errno`/`__sF`/`__system_property_get` 等）。
9. **P9 创新点三：6 大 OS 运行时契约自动重构（附实机 `Contracts` 截图）**：后台冻结→PushKit/BackgroundTasksKit、Binder→Want/CommonEvent/DataShare、权限沙盒、Bionic→musl、图形触控、OHAudio 低延迟。
10. **P10 创新点四：真编译 C++17 低延迟 NDK 直通桥（`libhq_native_bridge.so`）**：Hvigor + CMake + LLVM 编译 `arm64-v8a` + `x86_64` 双架构 `.so`；`OH_NativeXComponent` + GLES 3.0 + `OHAudio` FAST 无锁引擎 + Bionic 垫片。
11. **P11 实机展示与微秒级延迟实测（附实机 `NativeBridge` 截图）**：`Mali-G77` GLES3 `1224×630`，6/6 原生触控 **Last `0.95 ms` / P50 `2.21 ms` / P95 `8.90 ms`**，`OHAudio` 48kHz S16LE 诚实状态回显。
12. **P12 操作系统教学价值（对应 10% 评分项）**：4 个可复现高校 OS 上机实验（`OS_TEACHING_LAB_GUIDE.md`）+ 本地零门槛浏览器操作台 + 工程规范（12,449 行核心代码、372+ 项测试、GitHub CI 绿灯）。
13. **P13 第三方代码、工具与开源协议声明（赛事硬性合规页）**：集中披露 JADX、javalang、HarmonyOS SDK、5+2 个 F-Droid 外部样本与商业压测样本边界；源码 Apache-2.0、文档 CC-BY-SA 4.0。
14. **P14 学术诚信与 AI 辅助工具使用说明（赛事硬性合规独立页）**：如实披露 Codex 与 Antigravity（Gemini 4）使用场景、AI 辅助成果、团队人工架构决策与边界把关、全部 `(AI-assisted)` 提交记录与 `docs/ai-use-log.md` 索引。
15. **P15 总结、诚实边界与致谢**：总结核心价值、明确未验收边界（真机/签名 `not_run`、闭源 `.so` 不等价）、演示视频入口与 Q&A。
