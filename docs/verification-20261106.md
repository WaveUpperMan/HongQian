# 2026-11-06 首个外部真实 APK 案例

Power Calculator 的固定历史原始 APK 已完成 APK → 原生 ArkUI/HAP → 鸿蒙模拟器主要功能验证。
44 组操作、264 个界面状态全部通过，每步核对全部 10 个文字/输入/按钮值并保存布局和截图。
例如输入账单总额 1000、用量 100、固定费用 100 后，点击 PerUnitCost，界面显示 `Rs. 9.0/-`。清空账单总额后再点击，界面显示 `error computing values.`。

| 对象或阶段 | 实际结果 |
|---|---|
| 外部原始应用 | SumitBisht/Power-Calculator，MIT，2011 历史发布文件 Calculator0.1.apk |
| Manifest | net.sf.calculator / sumit_calc，versionName=1.0、versionCode=1 |
| 固定上游提交 | ed9ba713878dc1bf51d003e85a59b0991338e525 |
| APK SHA-256 | b3314fd00af283b7a136fe4f3331e0dc895c2f54ef2b1f9c4f74740fa66d302f |
| 本轮 HAP SHA-256 | 4722dbc01af09d2392d3ba3753a5f4a48129693bead44c8d7151069ea14fba50 |
| 转换输入 | 仅 APK；转换子进程结束后验证器才读取 oracle |
| 独立 JVM 预期 | APK 的 JADX Java 重编译，窄 Android API 替身；未使用 IR |
| 主机 IR 对照 | 44 组 / 264 快照通过 |
| SDK 编译 | 实际 DevEco/HarmonyOS SDK，unsigned HAP，通过 |
| 安装 | 现有本地模拟器免签安装，通过 |
| 鸿蒙模拟器交互 | 44 组 / 264 状态通过 |
| 自建监听器回归 | 冻结真实 DEX APK → HAP → 模拟器，7 个状态通过 |
| 本地自动化 | 284 项通过，真实监听器 APK 测试已启用 |
| 远程 Windows CI | 284 passed in 15.79s，7 组 JVM/Node 主机对照通过 |
| 开发者签名、物理设备、Android 设备及双端对照 | 未运行 |

GitHub CI：[运行 42175526955](https://github.com/WaveUpperMan/HongQian/actions/runs/42175526955)，代码提交 `ad701eb0b015608a6fcb181313622aef8490a548`。
来源、许可证、冻结预期和团队复现命令见[真实案例](../fixtures/external/power_calculator_01/README.md)。
完整索引见[证据索引](../records/2026-11-06/evidence-index.json)，过程与失败见[工作日志](../records/2026-11-06/work-log.md)。

## 新增能力与原始失败

首次真实 APK 转换因 Activity 接口点击回调阻塞。随后扩展通用 TableLayout/TableRow、
注册 this 的点击接口、私有无参 void helper、已证明数字输入的 Double.parseDouble、
binary64 运算/文字输出、单一未使用 Exception catch；没有按包名生成模板或删掉上游功能。
匿名监听器真实 APK 又暴露了私有字段访问桥，按完整签名和 AST 证明更新语义后才支持。
原首次失败、错误测试脚本和修复批次均原位保留。

本地及远程额外对照 10,130 个 binary64 文本、1510 组数字输入解析；均与 JDK21 一致。
这是一组边界/固定随机语料的主机检查，不是全值或所有 Android 版本证明。

## 独立性和验收边界

找不到与该旧 APK 匹配的原始 JVM 类，参考使用 APK 反编译 Java 重编译。
该参考不能独立排除 JADX 解码错误，因此没有宣称 Android/鸿蒙双端等价。
44 组只使用 ASCII 数字或空字符串；另外30组绕过原输入过滤的 API 探针保留但不计入 UI 验收。
未证明布局像素、主题、输入法编辑过程、生命周期恢复、性能或物理设备行为。
自建监听器7步单独统计，不冒充第二个真实外部应用或盲测。

镜像包为7.0.0.107；Guest报告OpenHarmony-7.0.0.105/API26，分别保留原值。
本轮生成报告仍分别记录编译阶段；通用验证器的 `summary.json` 承载独立安装/模拟器结果，
未调用仅适用于旧四样例的 `record-emulator`。不能把旧报告中的 not_run 改写为假设备证据。

## 完整性复核与本地材料

11月11日复核时重新读取全部271份实际界面布局、271张PNG并校验哈希，逐步比对冻结预期，
核验 APK/IR/项目源快照/HAP 绑定及全部 HDC 命令结果。
Power 首轮验证器的报告路径随后被 build 更新；原转换报告可从已记录 stdout 逐字节恢复，
哈希一致。该元数据问题及修复另记在审计附录，没有覆盖原结果或伪称重跑设备。

本地原始目录为 `D:/HarmonyTools/evaluation/20261106/power-emulator-v1` 和
`listener-emulator-v1`。本地源码/证据包为 `output/deliverables/HongQian-20261106-evidence.zip`，
包的逐文件复读结果见 `records/2026-11-06/package-receipt.json`。
包不是比赛上传件；第三方APK、SDK缓存和开发者签名材料不纳入归档包或Git仓库。
