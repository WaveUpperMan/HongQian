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

## 本地图形操作台

起点为本地和远端一致的 `afe199c`。复核上一份证据包后，沿用已有 Python、JADX、DevEco Studio、HDC 和 HongQian_API26 模拟器。每次导入、构建和启动均写新目录，保存 APK 哈希、报告、命令、退出码、日志及产物。浏览器可下载生成的源码工程和未签名 HAP。

| 输入 | 本轮操作 | 结果 |
|---|---|---|
| 历史原始 Power Calculator | Chrome 文件选择 → 生成工程 → 构建 → 安装 → 启动 | 校验两个下载文件的哈希；在 OpenHarmony 7.0.0.105 找到对应包的可见窗口，取得 1320 × 2232 截图 |
| 自建 Service APK | 从浏览器拖入 → 查看原因 → 尝试构建 | 显示 BackgroundService 的全限定名，构建请求返回 409，无工程或 HAP |
| 外部 Fossify Calculator 1.4.0 | 通过同一本机接口导入 → ZIP 预检 | 确认 4 种 ABI 各含 1 个原生库，停止于预检，构建请求返回 409 |

首次浏览器验收两路跑通。检查截图后，第二轮加入具体组件名、中文诊断和窄屏三列进度布局，重新用两个 APK 验收。另核对窄屏无水平溢出、刷新和历史记录恢复。构建临时工程从该任务的归档工程解压，每次重试独立留证。启动检查只覆盖安装、当前可见窗口和截图。本轮没有重放旧的 44 组行为轨迹。

全套测试 294 项通过，包含新增的 10 项工作台回归，覆盖中断、重试、篡改、重复提交、原始输入隔离和跨来源请求。浏览器、设备及主机验收原始记录在 `artifacts/workbench-20261111`，正式操作台默认端口 8766。首轮开发实例使用 8765 和独立的记录位置。本轮不重新搭建环境，未使用签名密钥。全部五次导入的哈希、布局和截图位置见[证据索引](workbench-evidence-index.json)。

功能提交 `97470e0` 已推送至私有 main。[Windows CI](https://github.com/WaveUpperMan/HongQian/actions/runs/42997764535) 通过全套 294 项测试及主机语义对照，下载的 CI 日志和提交号已核对。[CI 回执](workbench-ci.json)。

本地源码与证据包 `output/deliverables/HongQian-20261111-workbench.zip` 共 1122954 字节，逐项校验 394 个文件。包内含两轮浏览器验收、模拟器 HAP / 布局 / 截图、阻塞报告、主机与 CI 日志，以及提交前格式检查的首次失败和修正记录。原始第三方 APK 留在本机。[压缩包校验回执](workbench-package-receipt.json)。
