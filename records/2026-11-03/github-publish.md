# GitHub发布完成回执

日期：2026-11-03（Asia/Shanghai，承接前日发布准备）。

- 公开仓库：[WaveUpperMan/HongQian](https://github.com/WaveUpperMan/HongQian)。
- 默认分支main，本地origin已绑定；首次上传包含全部6个已有/新增提交，没有压成一次源码快照。
- 首次公开代码提交：`502e85010d464e5fe418c12e7e201a4d63a6120e`。
- Git push退出0；git ls-remote与本地HEAD一致，随后工作区干净。命令记录位于
  `artifacts/github-publish-20261102/push-first`及`remote-verify-first`。
- GitHub连接器重新读取远程README，确认协作入口与实际能力边界已公开。
- 首次远程CI：[运行41477151213](https://github.com/WaveUpperMan/HongQian/actions/runs/41477151213)，
  conclusion=success；实际202 passed in 17.71s，7组JVM/Node主机对照全部通过。
  远程是全新Windows runner，实际下载校验工具、重建自有APK、JADX解码和执行主机检查。
- 下载CI日志artifact 13157733446并读取pytest/semantics原始输出；7496字节，
  SHA-256 `e269f9fdae8b4d8d8ddf2614efb303a202dae64be2b69776ed9c4c99900df309`。
  文件与API元数据保存在`artifacts/github-publish-20261103/ci-evidence-v2/`。

认证由用户本人在GitHub设备授权页面完成；凭据仅由Git Credential Manager保管。
日志不包含认证token、密码或私钥。初次非交互Git推送失败、首次日志下载TLS错误均保留原批次。
通过凭据管理器进行正常API认证并改用系统curl下载CI日志后，使用新目录完整取回证据；
没有关闭TLS证书校验，也未继续操作被停止的浏览器自动化。

Git仓库包含自有源码、测试、样例源、文档、AI说明、工作日志索引、贡献指南、Issue/PR模板及CI。
第三方APK、SDK、缓存、签名材料、原比赛PDF和本地证据大文件没有上传。
本地证据路径仅供持有本机材料的队员核验，不表示这些文件可从GitHub在线下载。

成员可以fork并提交PR；有写权限的成员使用功能分支。没有自动添加未知成员或共享账号。
协作说明见[CONTRIBUTING.md](../../CONTRIBUTING.md)，新聊天仍先读[HANDOFF.md](../../HANDOFF.md)。

本次新增验证属于Windows主机CI，不是HarmonyOS编译、模拟器、物理设备或双端等价验证。
真实外部APK成功案例仍为0，接下来继续真实样本选择和动态监听器APK/HAP验证。

## 后续可见性变更

用户随后明确要求仅自己与合作者访问/修改，仓库已由public改为private。
本文件保留最初公开发布的历史事实，当前状态以[可见性变更记录](github-visibility.md)为准。
