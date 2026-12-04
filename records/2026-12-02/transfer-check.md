# 2026-12-02 Antigravity 接手核对

本阶段起团队引入 Antigravity 工具链继续鸿迁项目研发。此记录用于核对切换前后的 Git 与环境基线。

## Git 起点

- 本地目录为 D:/2026年操作系统设计赛-华东区域赛-鸿蒙操作系统专项赛道/HongQian
- 私有仓库为 https://github.com/WaveUpperMan/HongQian，默认分支 main
- 2026-12-02 核对时，本地 HEAD 与 origin/main 同为 decdec63d1be2a934cd3ae43f777be389a00a3ff，工作区无未提交修改。
- 随后的两次提交只更新交接记录并更正 README 的历史测试数字，未修改程序。最终提交号以此任务的 Git 为准。
- 最近代码提交 97470e0f9e2224941bf5d65315d6046df09969d9 增加了本地 APK 迁移操作台。其后的提交只记录了经过验证的工作台证据包和 CI 回执。
- Windows CI 对应 97470e0，执行 294 项测试并通过，另有 7 组主机语义对照通过。对照范围是主机，不是 Android 或鸿蒙设备。详见[CI 回执](../2026-11-11/workbench-ci.json)和[操作台证据索引](../2026-11-11/workbench-evidence-index.json)。

## 已有结果与文件入口

- 首个真实外部 APK 是 MIT 许可的历史版 Power Calculator。11月6日已有 44 组、264 个鸿蒙模拟器界面状态和 264 个独立主机预期快照通过。来源、冻结预期、范围限制及复现方法见[案例说明](../../fixtures/external/power_calculator_01/README.md)和[11月6日验证记录](../2026-11-06/work-log.md)。
- 11月11日图形操作台已经真实导入此 APK，生成工程、构建 HAP、安装并在已有 OpenHarmony 模拟器中启动，保存窗口截图。此轮只检查应用窗口可见，没有重放 44 组交互。
- Service 样例在转换阶段阻塞，Fossify Calculator 1.4.0 在预检阶段发现 4 种 ABI 原生库并阻塞。没有为两者生成 HAP。
- 最新工作日志和阶段详情见[11月11日工作记录](../2026-11-11/work-log.md)。下载包和文件 SHA-256 回执见[本地证据包回执](../2026-11-11/workbench-package-receipt.json)。

## 本机沿用方式

- .venv/Scripts/python.exe、JDK、JADX、DevEco Studio、HarmonyOS SDK API 26 和 HongQian_API26 模拟器已安装。具体版本是11月证据中的现场记录。执行 python -m hongqian doctor 和 Git 检查以核对当前状态，不要重新安装或注册。
- 根目录的 启动鸿迁操作台.cmd 会在本机启动网页操作台。上次默认端口为 8766，交接核对时服务未运行。每次任务历史写入 D:/HarmonyTools/workbench/runs。
- 修改代码前先核对 README.md、docs/support-matrix.md 和 docs/ir-contract.md。比赛项目的正式规则仍在仓库父目录的原始 PDF 中。
- 继续采用 APK 输入边界。未知业务必须阻塞，区分主机、构建、安装、模拟器窗口与行为验收。保留失败原件和原有日志，每次修复另用新目录。不要把 API 凭据或开发签名放进代码、仓库或日志。

## 建议的下一阶段

先研究单页面应用的本地存储迁移。选一份许可证、来源和 APK 哈希都可追溯且具有明确持久化读写行为的真实 APK。先固定独立预期，确认模拟器在关闭再启动后仍能读回已保存值，再实现最小迁移子集。若本机没有合适输入，先搜索并保存候选来源与支持边界，再继续。开发签名、物理真机及 Android 与鸿蒙双端对照仍未验收。
