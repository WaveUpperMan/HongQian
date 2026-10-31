# 2026-11-01 技术验证快照

本次实现为 v0.1 受限原型。验证通过不等于已经生成可安装HAP。

- 本地测试：37项全部通过，无跳过。
- 输入：3类自建正例（计数器、文本回显、整数求和）、1个计数器变体、1个后台Service负例。
- 4份支持范围内APK自动生成原生ArkUI工程；Service负例被阻塞且不生成工程。
- 原始javac字节码配合窄范围Android API替身，与生成处理逻辑在Node/V8中的执行结果，7组主机端轨迹一致。
- 覆盖普通点击、复位、中文和空文本、int32溢出与非法数字异常。
- 这些都是自建微型样例，不是外部应用盲测，不计算通用APK迁移成功率。

## 尚未验证

HarmonyOS编译、HAP签名、安装、安卓设备行为、鸿蒙设备行为与双端对照均为not_run。
本机没有检测到DevEco/HarmonyOS SDK，尚待开发者账号与官方工具链准备。

## 复现

```powershell
.\.venv\Scripts\python.exe scripts\run_validation.py
```

此命令会创建新的验证目录，原始日志和每个样例的IR、生成工程、逐阶段报告均保留。
最新验证路径见output/latest-validation.txt。原始APK与构建日志在artifacts/中。

## 本次记录

- 验证运行（UTC）：20261031T184506Z
- 输出目录（项目内）：output/validation-20261031T184506Z
- pytest 原始结果：`37 passed in 12.33s`
- 主机对照：7组，passed=true
