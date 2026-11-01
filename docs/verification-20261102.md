# 2026-11-02 独立语料与证据验证

本轮新增APK归档体检、通用内联控件接收者解析、运行时约束检查及Java数字解析修正。
两份独立AI封存APK在冻结基线上的首轮转换均失败；修复后两份均编译、安装并通过
完整80步鸿蒙模拟器检查。首次失败保留原位，不计作首轮盲测成功。

| 验收项 | 实际结果 | 范围 |
|---|---|---|
| 独立作者原始JVM类 | 80/80状态快照一致 | 窄范围Android替身，主机运行 |
| 转换后IR | 80/80字段及控件快照一致 | 2种独立应用、4条完整轨迹 |
| 官方SDK编译 | 两份unsigned HAP通过 | API26，完整版本与日志留存 |
| 鸿蒙模拟器交互 | 80/80界面状态一致 | 9、5、53、13步，逐步保存布局与截图 |
| 原有主机语义回归 | 7组通过 | JVM原始类与生成逻辑的Node执行 |
| 本地自动化测试 | 165 passed in 9.39s | 前端、语义、体检、构建/证据及验证驱动 |
| 已揭示源码重建 | 2份真实APK构建并验证签名，80主机快照通过 | 已知源码回归，不是新的盲测 |
| Fossify Calculator 1.4.0 | 识别4种ABI原生库，阻塞、不生成HAP | 真实外部应用负例 |

## 公平性与原始记录

冻结基线提交为d31c0c2；首次结果SHA-256为
`beeeb0135a14cc529a01c9a62da9c680bac266a21acfea439540d1bee2cfad24`。
独立作者在制作APK期间不读取转换器、旧样例业务代码和测试；首轮结束封存后，
才揭示源码/预期。验证程序在独立子进程中完成APK转换后，才读取oracle。
这属于输入隔离，不是操作系统文件访问沙箱，也不是外部真实应用或队员人工盲测。

首轮失败原因是直接使用`((TextView)findViewById(...)).setText(...)`等写法，
旧前端只能识别先绑定字段的方式。修复接收者、类型和资源ID解析后重新生成新工程，
没有按包名提供特殊模板，没有修改原APK/预期，也没有手改某份ArkTS输出。

工作日志见`records/2026-11-02/work-log.md`。逐轮证据位于
`artifacts/evidence-20261102`；原始长轨迹位于
`D:/HarmonyTools/evaluation/20261102/verified-emulator`。
新挑战的最终运行状态以该目录`summary.json`及每例`emulator/result.json`为准；
生成阶段的report.json保留对应阶段快照，不将其当成完整设备验收汇总。

## 重现

已揭示语料在`fixtures/independent-20261102`。按该目录README可重建APK，再执行：

```powershell
.\.venv\Scripts\python.exe scripts\validate_sealed_challenges.py --manifest D:/HarmonyTools/challenge-rebuild/new-run/manifest.json --oracle fixtures/independent-20261102/oracle.json --out D:/HarmonyTools/evaluation/new-run --emulator
```

构建/结果目录必须新建，模拟器必须先启动。UTF-8输入文件与shell指令分开，
输入文本不拼进命令；原始Windows参数通道损坏emoji的失败探针同样保留。
SDK/JDK/Node/hdc版本、APK/HAP/源码哈希、原始命令和退出码均在证据中。

## 提交边界

开发者签名、物理设备、安卓/鸿蒙双端设备等价、队员人工盲测仍未完成。
不能从这两个小型应用推算通用迁移成功率。外部真实应用的支持率当前没有正例。
Fossify来源为[官方1.4.0发布](https://github.com/FossifyOrg/Calculator/releases/tag/1.4.0)，
外部APK仅用于静态检查，证据包保留下载来源和摘要，不包含该第三方APK或SDK。
源码重建会因新测试签名改变APK哈希，不能替换最初封存的原始哈希。

本地证据包由package_evidence.py生成，包含源码、AI记录、失败/成功日志和截图，
附逐文件SHA-256与整包回执；本轮没有执行比赛平台上传或发布。
