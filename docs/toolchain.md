# 本机构建与部署

2026-11-01 实际核对：DevEco Studio 26.0.0.865，HarmonyOS SDK 包
26.0.0.105（API 26），Hvigor / ohos-plugin 6.26.9，OHPM 26.0.0.630，
工具链自带 Node 24.14.1、JBR 25.0.2。安装位置为
`D:/HarmonyTools/DevEco Studio`。JDK 21 仍用于 Android 样例及主机端 Java 对照。

## APK 到未签名 HAP

在 HongQian 根目录运行：

```powershell
.\.venv\Scripts\python.exe -m hongqian doctor
.\.venv\Scripts\python.exe -m hongqian convert artifacts\apks\counter.apk --out output\example
.\.venv\Scripts\python.exe -m hongqian build output\example\harmony
```

`convert` 仍只读取 APK 及其临时解码结果。`build` 不读取 Android 源码，先将
生成工程复制到 `D:/HarmonyTools/builds/<本次编号>`，再执行 OHPM 和 Hvigor。
Hvigor 实测拒绝中文工程路径；此构建副本避免搬移比赛资料。每次副本全新创建，
旧 HAP 不能作为新构建成功的证据。缓存位于 `D:/HarmonyTools/caches/`，不修改
用户 HOME。SDK 和 JDK 环境只注入构建子进程。

生成工程下的 `build-evidence/<本次编号>/` 保留：

- 构建前源文件清单和 SHA-256、实际工具版本。
- OHPM / Hvigor 原始输出及退出码，包括错误和警告。
- 新产生的 unsigned HAP、SHA-256 与构建结果 JSON。

只有命令成功且新 HAP 通过结构检查时，才更新编译结果为 `passed_unsigned`。
Hvigor 即使打印 `SignHap` 任务结束，也可能只是跳过签名；没有 signingConfig 时
不能将其描述为签名成功。此构建命令专门生成未签名包，拒绝自动处理签名配置。

`--sdk-version '6.0.0(20)'` 控制最低兼容版本。编译器使用当前安装的 SDK，
没有把最低版本硬写成 compileSdkVersion。编译产物的 module.json 会保留实际 SDK 信息。
SDK 编译成功不代表已在最低版本系统上运行通过。

## 无实体设备时

先下载本地 phone 模拟器镜像，并把镜像和实例目录显式设置到 D 盘。
已下载 HarmonyOS 7.0.0 / API 26 镜像（7.0.0.107），位于
`D:/HarmonyTools/Emulator/images`；实例 `HongQian_API26` 位于
`D:/HarmonyTools/Emulator/instances`，4GB内存、6GB虚拟存储。
用户已分别明确同意下载SDK协议与首次启动的软件许可协议。

本机端口10000被百度网盘服务占用，启动模拟器使用10001，保留原服务：

```powershell
& 'D:\HarmonyTools\DevEco Studio\tools\emulator\Emulator.exe' -start HongQian_API26 -instancePath 'D:\HarmonyTools\Emulator\instances' -imageRoot 'D:\HarmonyTools\Emulator\images' -hdcPort 10001
```

第一次环境检查提示Hyper-V未启用。BIOS虚拟化已开启，但Windows的
HypervisorPlatform、VirtualMachinePlatform均未启用；系统是Windows11家庭版。
`scripts/configure_emulator_windows.ps1` 默认只诊断，`-Enable`模式需要管理员权限，
启用系统现有这两项组件并保留日志，明确不自动重启。用户已授权本次启用操作，
管理员执行已完成，两项均返回RestartNeeded=true；尚未重启。
日志与JSON位于 `D:/HarmonyTools/host-setup`。重启后仍须重新验证模拟器是否能启动，
不能把组件安装等同于模拟器运行成功。

完整Hyper-V角色不受Windows家庭版支持；这里没有使用非官方脚本强装完整角色。
家庭版现有虚拟化组件是否足以让此版本鸿蒙模拟器运行，尚待重启后实测。
参见[华为模拟器错误码00801001](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/ide-emulator-faqs)
及[微软Hyper-V版本要求](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/get-started/install-hyper-v)。

基础 ArkUI 应用通常可在模拟器上免签安装；部分 Kit 另有签名要求。
模拟器测试只能记录为模拟器运行，不能写成物理真机验证或真机性能测评。
本项目的安装与交互结论以对应 HAP 哈希、hdc 日志和界面证据为准。

## 真机调试签名

用户已完成个人开发者实名认证。取得可调试的原生鸿蒙设备后，连接设备并开启
对应的开发者调试选项。在英文路径的工程中打开：
`File > Project Structure > Project > Signing Configs`，使用本人账号 Sign In。
普通测试应用可按官方“未关联注册应用”流程勾选
`Automatically generate signature`。关联 AGC 应用时走对应的关联流程。
DevEco Studio 26.0.0 也支持先将调试设备注册到 AGC，再申请自动签名。

生成的 p12、csr、cer、p7b 和密码由用户本地保存，不进入仓库、报告或聊天。
迁移应用使用新鸿蒙包名及开发者身份，不继承原 APK 的 Android 签名、账号权限
或后台服务身份。签名完成后仍需核验安装和实际交互，才能分别更新对应状态。

官方来源（2026-11-01 读取）：

- [命令行构建](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/ide-command-line-building-app)
- [自动签名](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/ide-signing-auto)
- [模拟器与真机差异](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/ide-emulator-specification)
- [模拟器命令行](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/ide-emulator-command-line)
