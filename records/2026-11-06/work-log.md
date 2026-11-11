# 2026-11-06 继续真实 APK 案例

## 续接核对

- 读取 HANDOFF、AGENTS、README、支持矩阵、IR 契约和 11 月 5 日日志，核验 Git。
- 起点 main/ origin/main 为 `afd32da68c606d73cfa4622d36e0f4fdcaf9606b`；
  前轮未提交的转换器、夹具和验证器修改仍在，保留并接续；fetch 后没有远程新提交。
- 前轮 Power Calculator 构建退出 0，证据为
  `artifacts/real-apk-20261105/build-power-v1`；尚无模拟器验收，不能将构建等同成功迁移。
- 重用原 DevEco/API26/工具和 HongQian_API26 实例。启动后通过 HDC tconn 恢复
  127.0.0.1:10001；启动日志位于 `artifacts/real-apk-20261106/emulator-launch`。
- 本轮未新增并行代理，接管前轮未完成文件；没有重装 SDK、重建账户或覆盖旧失败。

## 发现与修复

- 前轮 double-reference-first 因 Python 多行字符串中的换行转义导致 Node 脚本语法错误。
  改为原始字符串；Windows stdin 的 CRLF 又使数字输入被误判，改为 CRLF/LF 分行。
- focused-host-v1 因 pytest 的 --basetemp 父目录不存在失败，创建父目录后换 v2；
  v2 为 66 通过、1 失败（上述 CRLF）；修复后 v3 的 17 项全部通过。
  格式化对照超过 1 万个 binary64 值；解析对照 1510 组输入，JDK/Python/Node 一致。
- 通用案例验证器测试使用临时目录，去掉对通用工具输出盘符的硬编码；本机实际证据仍在 D 盘。
- 新增 double 运算、NaN/Infinity、精度边界、空输入 catch、输入过滤和实际生成处理器测试。
- 全量 `all-tests-v1`：284 passed in 32.08s，显式启用冻结的真实匿名监听器 APK，未跳过该用例。
- 将真实案例来源、MIT 许可、冻结预期和可重建 JVM 参考脚本纳入 Git，APK/HAP 仍忽略。
  `reference-reproduction-v1` 使用新目录重建，44 组/264 快照与冻结预期全部一致。
- CI 增加匿名监听器 APK 构建并启用真实 DEX 测试；旧七组语义对照增加 --out，拒绝覆盖旧目录。

## 当前验证批次

真实应用完整转换/主机/HAP/模拟器批次：
`D:/HarmonyTools/evaluation/20261106/power-emulator-v1`。
命令及退出记录：`artifacts/real-apk-20261106/power-emulator-v1`。
开始运行时 44 组/264 主机快照通过；最终设备结果和收尾索引在本文件后续追加。

保留的边界：独立预期是 APK 反编译 Java 的 JVM 重编译，不是 Android 设备；
开发者签名、物理鸿蒙设备、双端设备对照、完整生命周期均未验收。

## 代码提交与远程主机验证

- 代码提交71d9014已推送；GitHub CI 42174932748 完成成功，实际284项测试和7组主机对照通过。
  ci-code-v1 首次下载日志时遇到 TLS EOF；ci-code-v2 新批次完整取回并校验，未关闭证书验证。
- 私有状态现场核验 private=true，现有成员为所有者WaveUpperMan及有写权限的KLUOSHEN。
  本轮仅核查，没有新增邀请或修改成员权限。旧HANDOFF只列所有者已过时，收尾时修正。
- 审计发现通用验证器引用的转换报告会被build更新，修复为保留不可变转换阶段副本。
  这是证据引用修正，不改转换器或生成HAP；新增回归断言后all-tests-v2：284 passed in 34.77s。
  正在运行的power-emulator-v1使用已提交旧版验证器，后续另存审计附录解释旧报告阶段哈希，
  不覆盖该原始运行结果，也不会为元数据修正改写预期或宣称重新执行设备。
- 原七组JVM/Node主机对照在新的legacy-host-comparison-v1目录全部通过。

## 最终设备验收（2026-11-11复核补记）

Power 44组/264快照、监听器自建夹具1组/7快照全部通过实际鸿蒙模拟器；
每步记录真实布局和PNG。两份新HAP的SHA-256分别为
4722dbc01af09d2392d3ba3753a5f4a48129693bead44c8d7151069ea14fba50、84079f32e0561d6244d474732d609fa2a4d5f41fa0efc22616fca39cc79eb3d2。
审计脚本重新读取全部271份布局及271张PNG，核验预期、项目源快照、HAP和命令结果，全部通过。
Power转换阶段旧报告由stdout逐字节恢复且哈希一致，单独记录审计附录，不覆盖旧summary。
终版代码ad701eb的远程CI 42175526955成功，284 passed in 15.79s，7组主机对照通过。
本轮仅为受限UI域主要功能验证；无Android设备/物理鸿蒙/签名/双端等价结论。
