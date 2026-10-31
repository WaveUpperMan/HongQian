# 鸿迁 HongQian

**APK 输入的受限 Android → 原生鸿蒙迁移与行为验证原型。**

本项目用于2026年操作系统设计赛华东区域赛鸿蒙专项的前期技术验证。
输入是 APK，转换器不读取原始 Android 工程，也不根据包名选择人工重写模板。
当前仅支持一个很小的传统 View / Java 逻辑子集；不具备通用安卓兼容能力。

## 目前实际完成的部分

- 构建真实 APK：二进制 AndroidManifest/XML 资源、DEX、测试签名。
- APK → JADX 临时反编译结果 → Java AST → 类型化中间表示。
- 恢复基础界面、XML 点击事件、int32 计算、输入/文字更新。
- 从中间表示生成 ArkTS/ArkUI 工程和逐阶段迁移报告。
- 对 Service、JNI、多 DEX、未知业务语句等明确阻塞。
- 提供主机端语义测试和独立 Java 字节码 / 生成逻辑对照。

**尚未完成：HarmonyOS SDK 编译、HAP 签名、安装、真实鸿蒙交互验证。**
生成目录名为 `harmony` 不代表已经生成 HAP。各报告均保留 `not_run` 状态。

## 本机快速使用（PowerShell）

在本目录执行：

```powershell
.\.venv\Scripts\python.exe -m hongqian doctor
.\.venv\Scripts\python.exe -m hongqian convert artifacts\apks\counter.apk --out output\my-counter
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\verify_host_semantics.py
```

输出目录必须为空，防止覆盖已有工作。转换成功后可以在 DevEco Studio 中打开
`output/my-counter/harmony`，配置实际安装的 SDK 和自己的调试签名，再构建运行。

修改 SDK 参数示例：

```powershell
.\.venv\Scripts\python.exe -m hongqian convert input.apk --out output\new-run --sdk-version '6.0.0(20)'
```

## 重建环境和样例

需要 Python 3.11+、JDK 21（本机已安装）、Node.js，以及网络。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe scripts\bootstrap_tools.py
.\.venv\Scripts\python.exe scripts\build_android_fixtures.py
```

若系统 `python` 是 Windows 应用商店占位符，请改用已安装解释器的实际路径。
工具下载到本目录 `tools/`；引导脚本固定版本并校验官方公布的校验和。
自建 Android 调试密钥只用于本地样例，与鸿蒙签名无关，保存在被 Git 忽略的目录。
样例可重新构建，但时间戳和测试密钥会影响 APK 哈希，不承诺逐字节相同。

## 阅读顺序

- [支持范围与限制](docs/support-matrix.md)
- [中间表示契约](docs/ir-contract.md)
- [第一阶段验收标准](docs/milestones.md)
- [AI 辅助与来源记录](docs/ai-use-log.md)
- [第三方工具与参考](docs/references.md)

验证中使用的源码是独立测试参考，转换器本身只接收 APK。主机 JVM 的 Android API
替身和 Node/V8 的生成逻辑测试均不能替代设备运行，也不能作为性能评测结果。

源码按 Apache-2.0 提供；`docs/` 中本团队撰写的文档按 CC-BY-SA-4.0 提供。
引用的官方文档和第三方工具分别遵循其自身许可，不纳入本团队原创贡献。
