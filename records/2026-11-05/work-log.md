# 2026-11-05 续接工作记录

目标：继续首个真实开源APK迁移案例，并补齐匿名监听器的真实APK/HAP验证。

## 现场恢复

- 已重读HANDOFF、AGENTS、README、支持矩阵、IR契约及最近工作记录。
- 起始本地HEAD为afd32da，main跟踪私有仓库WaveUpperMan/HongQian，工作区干净。
- Python 3.13.1、JDK21、JADX1.5.6、DevEco与SDK仍可检测；HDC首次查询为[Empty]，
  表示当前模拟器未连接，不是尚未搭建。沿用既有实例及工具，不重装SDK。
- 旧里程碑已有完整性核验，本轮不重做旧80步、也不把它作为新增监听器的设备证据。
- 新一轮命令使用scripts/run_recorded.py和全新artifacts/real-apk-20261105目录。

## 工作分工与边界

- 并行取得可审计真实上游APK，必须运行实际inspect/convert并保存首轮结果，不能只堆候选名单。
- 独立补建匿名监听器真实DEX测试夹具；明确其为自有回归，不冒充外部应用。
- 主代理负责工具链、实际HAP构建/模拟器、前端通用缺口、集成验收与Git记录。
- 首次失败原位保留；转换器只接收APK，不读上游源或预期；未知业务继续阻塞。

结果将在本文件追加，未执行的阶段不写成已通过。

## 本日已落盘结果（次日核验后补记）

选定 MIT 许可 Power Calculator 原始 Releases/Calculator0.1.apk，固定上游提交与 SHA-256，
完整来源见 artifacts/real-apk-20261105/candidate-study-1/candidate.json。首次因接口回调阻塞，
保留 power-01-conversion-first；0.2/0.3 的失败也保留，未改写应用删除功能。
扩展通用表格布局、Activity 点击接口、私有无参 helper、数字输入 double 和有限 catch。
真实匿名监听器夹具首次因 Java 编译器私有字段桥阻塞，保留首轮；按完整 AST 证明桥语义后修复。
Power 的 44 组/264 个主机 IR 快照通过，HAP 已真实构建；本日没有模拟器验收结论。
浮点参考测试因测试脚本转义错误中断，未把失败当成功。续接与最终证据见 ../2026-11-06/work-log.md。
