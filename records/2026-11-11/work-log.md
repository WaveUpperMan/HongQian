# 2026-11-11 真实 APK 案例复核与归档

11 月 6 日两批模拟器命令均已退出 0。本日沿用已有产物逐步复核。Git fetch 后本地和远程 main 均指向 `ad701eb`。

| 案例 | 预期来源 | 主机快照 | 实际模拟器布局及截图 | HDC 命令 |
|---|---|---:|---:|---:|
| 上游 Power Calculator 原始 APK | APK 反编译 Java 在 JDK 21 执行 | 264 | 264 | 2472 |
| 自建匿名监听器 APK | 夹具源码预期 | 7 | 7 | 67 |

复核重新打开布局，按应用包、控件 ID、控件类型和可见性取出文字，检查每步动作和全部预期值，并复读每张 PNG 的尺寸与 SHA-256。两份安装 HAP 与对应构建产物哈希一致。Power 的原始转换报告从已保存的转换命令标准输出复原，逐字节哈希一致。

`artifacts/closeout-20261111/audit-execution-v1` 保存复核命令、退出码和输出。两份摘要哈希、源 APK、HAP、冻结预期及历史失败入口见[证据索引](../2026-11-06/evidence-index.json)。

本日通过 GitHub API 再次确认仓库为私有，写权限账号为所有者 WaveUpperMan 和合作者 KLUOSHEN。查询回执位于 `artifacts/closeout-20261111/github-current`。验证代码对应的 [Windows CI](https://github.com/WaveUpperMan/HongQian/actions/runs/42175526955) 通过 284 项测试和 7 组主机对照。

本地证据包包含跟踪源码、两份原生工程和 HAP、冻结预期、主机与模拟器记录、失败日志和复核脚本。外部原始 APK 通过固定上游提交和 SHA-256 定位。包生成后单独提交[校验回执](../2026-11-06/package-receipt.json)，以便队员核对所用源码提交。

证据包对应源码提交 `e474a546c7ce43e8288ae07d6dfa25cd08a1533b`，共 51,087,629 字节。打包器逐项复读了 4,209 个文件并校验 SHA-256。压缩包 SHA-256 为 `1ca24749d9a777f0729bced680362ec2777d867b0196b212a4b9f989cedf6ad2`。
