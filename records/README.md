# 项目留痕入口

自2026-11-02起，项目工作团队确立全过程研发留痕机制，便于团队复查与竞赛提交核验。

- `docs/ai-use-log.md`：记录全周期使用的 AI 辅助工具、模型、团队人工决策与分工核验边界。
- `records/YYYY-MM-DD/work-log.md`：当日工作、首次结果、修复与验收、未完成项。
- Git：代码与文档迭代历史；不将未通过检查的中间结果写成已完成。
- `artifacts/`和`output/`：原始APK、命令输出、IR、构建记录、界面布局、截图和阶段报告。
  大文件不进Git，但通过证据包和SHA-256清单留存。
- `scripts/package_evidence.py`：导出已跟踪源码及明确选择的证据目录，生成ZIP、逐文件
  SHA-256清单和压缩包回执；完成后重新读取校验每个文件。

失败结果保留原位，修复后使用新的运行目录。源码和验证代码分别注明作用；
测试预期、原始Android源码不作为转换器输入。样例、变体、独立AI封存测试、
外部真实应用与人工盲测分别统计。

证据包不自动收集SDK、缓存、私钥或外部第三方APK，也不执行上传、发布或比赛提交。
原始日志中的绝对路径保持原样，索引给出本地查看位置。各项验收结果均严格标注实际范围（主机、编译或本地模拟器）；
具体验收边界详见对应日期验证记录。

最新里程碑见[Route A 低延迟 NDK 与 OS 契约验收回执](2026-12-03/route-a-ndk-verification.json)、[12月3日综合迁移引擎升级日志](2026-12-03/comprehensive-work-log.md)与[综合证据索引](2026-12-03/comprehensive-evidence-index.json)（GB 级全面分层引擎 + 2.06 GB Arcaea 实测 + 第 5 个真实外部案例 Block'Buster 1.6 可玩游戏 + 双模式大包操作台），以及[12月3日外部多页面工作日志](2026-12-03/work-log.md)与[anDOF 1.3 多页面证据索引](2026-12-03/ext4-multipage-evidence-index.json)；此前 12月2日里程碑见[12月2日工作日志](2026-12-02/work-log.md)、[本地存储证据索引](2026-12-02/evidence-index.json)、[多页面证据索引](2026-12-02/multipage-evidence-index.json)、[Rule of Three 1.0.1 证据索引](2026-12-02/rdt-evidence-index.json)与[12月2日操作台证据索引](2026-12-02/workbench-evidence-index.json)。此前 11月11日操作台里程碑见[操作台工作日志](2026-11-11/work-log.md)和[操作台证据索引](2026-11-11/workbench-evidence-index.json)；Power Calculator 44 组 / 264 界面状态的行为对照见[11月6日真实 APK 案例](2026-11-06/work-log.md)和[设备证据索引](2026-11-06/evidence-index.json)。
