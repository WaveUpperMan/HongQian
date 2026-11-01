# 2026-11-01 技术验证快照

本次实现为 v0.1 受限原型。已完成四份 APK 的原生未签名 HAP 编译，
设备安装和交互需要单独验证。

- 完整构建验收运行中本地测试65项通过；随后加强产物校验与状态重置，最新全套72项通过。
- 输入：3类自建正例（计数器、文本回显、整数求和）、1个计数器变体、1个后台Service负例。
- 4份支持范围内APK自动生成原生ArkUI工程；Service负例被阻塞且不生成工程。
- 四个原生工程全部由官方 SDK 编译成功，均为新产生的 unsigned HAP。
- 额外只读校验四个HAP的ZIP完整性、PANDA字节码头、模块JSON和包名一致性，全部通过。
- 原始javac字节码配合窄范围Android API替身，与生成处理逻辑在Node/V8中的执行结果，7组主机端轨迹一致。
- 覆盖普通点击、复位、中文和空文本、int32溢出与非法数字异常。
- 这些都是自建微型样例，不是外部应用盲测，不计算通用APK迁移成功率。

## 尚未验证

HAP签名、安装、安卓设备行为、鸿蒙设备行为与双端对照仍为not_run。
本机已安装DevEco Studio 26.0.0.865 / SDK 26.0.0.105（API26）。
模拟器镜像7.0.0.107已下载，并创建了HongQian_API26实例。启动遇到主机虚拟化
组件未启用，尚无hdc设备连接和安装证据。用户授权后，现有两项Windows组件已安装，
均返回需要重启，尚未重启；重启后再验收。未将镜像下载、实例创建或编译描述为
设备运行通过。环境操作日志已保留在artifacts/emulator-setup-20261101。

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

## 复现

```powershell
.\.venv\Scripts\python.exe scripts\run_validation.py --build
```

此命令会创建新的验证目录，原始日志和每个样例的IR、生成工程、逐阶段报告均保留。
最新验证路径见output/latest-validation.txt。原始APK与构建日志在artifacts/中。

## 本次记录

- 验证运行（UTC）：20261101T052243Z
- 输出目录（项目内）：output/validation-20261101T052243Z
- 该次pytest原始结果：`65 passed in 13.15s`；最后复核：`72 passed in 15.11s`
- 主机对照：7组，passed=true
- 每个样例harmony/build-evidence/中保留源码哈希、工具版本、完整构建日志和HAP。
- 四HAP加强校验结果：该次目录的strengthened-hap-checks.json。
