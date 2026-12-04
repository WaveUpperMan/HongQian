# 2026-11-01 技术验证快照

本次实现为v0.1受限原型。四份自建APK均完成原生未签名HAP编译、
本地鸿蒙模拟器安装和交互验证，覆盖3类样例与1个变体，共17个界面状态检查。

- 最新本地自动化测试102项全部通过；其中包含前端/语义、构建证据、模拟器驱动和状态登记测试。
- 输入：3类自建正例（计数器、文本回显、整数求和）、1个计数器变体、1个后台Service负例。
- 4份支持范围内APK自动生成原生ArkUI工程；Service负例被阻塞且不生成工程。
- 四个原生工程全部由官方 SDK 编译成功，均为新产生的 unsigned HAP。
- 额外只读校验四个HAP的ZIP完整性、PANDA字节码头、模块JSON和包名一致性，全部通过。
- 四HAP均实际免签安装并运行；每步核验应用窗口中的控件文本，保存布局JSON、截图和命令输出。
- 原始javac字节码配合窄范围Android API替身，与生成处理逻辑在Node/V8中的执行结果，7组主机端轨迹一致。
- 覆盖普通点击、复位、中文和空文本、int32溢出与非法数字异常。
- 这些都是自建微型样例，不是外部应用盲测，不计算通用APK迁移成功率。

## 尚未验证

开发者签名、安卓设备行为、鸿蒙物理真机行为与双端设备对照仍为not_run。
中文和空文本、非法数字异常的覆盖来自主机测试；没有把它们描述为模拟器输入测试。
本机已安装DevEco Studio 26.0.0.865 / SDK 26.0.0.105（API26）。
模拟器镜像包版本7.0.0.107，Guest报告OpenHarmony-7.0.0.105、API26。
经管理员权限授权启用Windows现有两项虚拟化组件并重启后，WHP虚拟化加速工作正常。
实例为HongQian_API26，HDC目标127.0.0.1:10001，系统组件日志保留在
artifacts/emulator-setup-20261101；运行证据归档在artifacts/emulator-20261101。

## 实际构建结果

| 自建样例 | 结果 | HAP中的Ark字节码大小 |
|---|---|---|
| counter | passed_unsigned | 14,944 B |
| echo | passed_unsigned | 13,796 B |
| sum | passed_unsigned | 15,224 B |
| counter_variant | passed_unsigned | 14,944 B |

Hvigor明确拒绝含中文的完整工程路径（错误00306003）。已将构建改为每次复制到
全新D盘英文目录；原比赛文件不搬移。生成器修正SDK配置：最低兼容版本与实际编译
SDK分开。所有四个样例均来自转换器重新生成的工程，没有人工修补单个输出。

构建仍有非阻塞警告，包括未显式固定targetSdkVersion、资源同名和loadContent
异常处理提示，均保留在原始日志中。无签名配置的警告是预期状态；Hvigor打印
SignHap任务结束不代表已签名。未对编译器、打包工具本身做反向修改。

## 实际模拟器交互结果

| 自建样例 | 实际结果轨迹 | 检查数 |
|---|---|---|
| counter | 7 → 10 → 13 → 7 | 4 |
| counter_variant | 12 → 10 → 8 → 12 | 4 |
| echo | Ready → Ready → Hello, Harmony → Hello, Harmony → Hello, Again | 5 |
| sum | 0 → 0 → 0 → -2147483648 | 4 |

echo包括仅修改输入而不点击的检查，结果保留旧值；点击后才更新。
sum输入为2147483647和1，验证Java int32溢出，没有把结果改为无限精度整数。
各样例的report.json已分别登记`installation=passed_emulator_unsigned`和
`harmony_emulator_behavior=passed`，并绑定本次HAP的SHA-256。

上述结果来自三批实际执行：counter先通过，第二批counter_variant通过，
但echo/sum被系统输入法首次隐私页面阻塞；经测试人员手动处理后，仅重跑这两个失败样例，
均通过。第二批原始失败结果和截图保持不变，没有把失败批次整批改成成功。
输入替换使用聚焦后Ctrl+A/Delete/硬件文本事件；隐私页面由测试人员手动确认。

运行证据汇总为artifacts/emulator-20261101/combined-summary.json，
可视索引为同目录index.md。归档保留原始路径，原始文件位于D:/HarmonyTools/evidence，
并未通过改写原始日志来获得成功状态。

## 复现

```powershell
.\.venv\Scripts\python.exe scripts\run_validation.py --build
.\.venv\Scripts\python.exe scripts\verify_harmony_emulator.py --out D:/HarmonyTools/evidence/new-run
.\.venv\Scripts\python.exe -m hongqian record-emulator D:/HarmonyTools/evidence/new-run/counter/result.json
```

此命令会创建新的验证目录，原始日志和每个样例的IR、生成工程、逐阶段报告均保留。
最新验证路径见output/latest-validation.txt。原始APK与构建日志在artifacts/中。
模拟器需先启动，四个样例的result.json分别登记；详见toolchain.md。

## 本次记录

- 验证运行（UTC）：20261101T052243Z
- 输出目录（项目内）：output/validation-20261101T052243Z
- 该次构建运行pytest：`65 passed in 13.15s`；最新全套：`102 passed in 18.46s`
- 主机对照：7组，passed=true
- 每个样例harmony/build-evidence/中保留源码哈希、工具版本、完整构建日志和HAP。
- 四HAP加强校验结果：该次目录的strengthened-hap-checks.json。
- 最新模拟器汇总路径指针：output/latest-emulator-evidence.txt。
