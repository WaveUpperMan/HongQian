# 新聊天交接入口

更新于2026-12-02。11月6日完成模拟器运行，11月11日完成操作台并复核归档。12月2日确认工作区干净，本地与私有 GitHub 的 main 同为 `decdec63`。接手先读本文件与 AGENTS.md，再核对 Git、日志和证据；沿用已安装环境。

## 项目与用户约束

鸿迁 HongQian 是APK输入的受限 Android → 原生鸿蒙迁移与行为验证工具，团队3人。
比赛为父目录原始PDF中的鸿蒙操作系统专项，未另行分配具体题目。
用户要求持续推进、全部留痕，不从零重搭环境；失败/修复分批保留、源码与预期隔离，
记录命令/退出码/版本/哈希/AI贡献/Git提交，不能把自建或主机证据冒充真实迁移。
转换器只读取APK及新解码文件，不读取上游工程或按包名套模板；未知业务必须阻塞。

## 最新实际结果

- 11月11日完成本地图形操作台。双击根目录的“启动鸿迁操作台.cmd”即可导入 APK。Power Calculator 从浏览器生成工程、构建、安装和启动均已实测。本轮取得真实启动窗口和截图。后台 Service 自建样例在转换时阻塞，Fossify Calculator 在预检时因 JNI 阻塞。本地全套 294 项通过。记录见 [操作台证据索引](records/2026-11-11/workbench-evidence-index.json)及[工作日志](records/2026-11-11/work-log.md)。
- 操作台功能提交 `97470e0` 的远程 Windows 检查通过 294 项测试和 7 组主机对照。新源码证据包 `output/deliverables/HongQian-20261111-workbench.zip` 校验 394 个文件。见 [CI 回执](records/2026-11-11/workbench-ci.json)和[压缩包回执](records/2026-11-11/workbench-package-receipt.json)。
- 首个真实外部案例：MIT许可的Power Calculator历史原始Calculator0.1.apk。
  已完成APK→原生HAP→鸿蒙模拟器：44组/264个界面状态通过，独立主机参考264快照通过。
  包的Manifest versionName实际为1.0；具体来源、哈希和可复现命令见下方案例目录。
- 预期是APK的JADX Java在JDK21中重编译并使用窄Android API替身；不是Android设备，
  也不是找到原始JVM类。验收限ASCII数字/空字符串的指定场景，不宣称完整双端等价。
- 真实DEX匿名监听器自建回归：7个HAP模拟器状态通过；单列，不算第二个外部应用。
- 11月6日版本的本地和远程 CI 曾通过284项测试。后续11月11日操作台版本通过本地及远程 Windows CI 各294项测试和7组主机对照，详见本页上方的[CI回执](records/2026-11-11/workbench-ci.json)。
- 代码提交71d9014；不可变转换报告修复ad701eb。后续文档/回执提交以现场Git为准。
- 新增表格行列、Activity点击接口、受限私有helper、结构证明的私有字段更新桥、
  数字输入double与单一Exception catch。详细限制以支持矩阵/IR契约为准。
- 开发者签名、物理真机、Android设备和双端设备等价、生命周期/性能仍未验收。
- 历史结果仍保留：4个自建样例17步；两份独立AI封存APK首轮0/2，修复后80主机/80模拟器步。
  Fossify Calculator 1.4.0因4种ABI原生库阻塞，无HAP。未知JNI/多DEX/业务仍应阻塞。

## 阅读与证据入口

1. AGENTS.md、README.md、docs/support-matrix.md、docs/ir-contract.md。
2. docs/verification-20261106.md、records/2026-11-06/work-log.md及evidence-index.json。归档复核见records/2026-11-11/work-log.md。
3. fixtures/external/power_calculator_01/README.md：冻结来源、预期和重建参考。
4. docs/toolchain.md、docs/ai-use-log.md；正式提交前重读父目录两份原始比赛PDF。

本轮原始设备证据：D:/HarmonyTools/evaluation/20261106/power-emulator-v1和listener-emulator-v1。
命令/首次失败：artifacts/real-apk-20261105、real-apk-20261106、listener-apk-20261105。
新本地源码/证据包：output/deliverables/HongQian-20261106-evidence.zip，
回执records/2026-11-06/package-receipt.json。旧20261102证据包保持原样。
完整逐字AI交互以原聊天为原始记录。本地包未作比赛上传，大文件不在GitHub仓库。

## 现有环境

项目：D:/2026年操作系统设计赛-华东区域赛-鸿蒙操作系统专项赛道/HongQian。
Python使用.venv/Scripts/python.exe（3.13.1）；JDK21/JADX1.5.6已安装。
DevEco：D:/HarmonyTools/DevEco Studio；SDK API26/26.0.0.105。
模拟器HongQian_API26；镜像7.0.0.107，Guest报告OpenHarmony-7.0.0.105。
镜像/实例在D:/HarmonyTools/Emulator/images、instances。HDC目标127.0.0.1:10001；
若list targets为空，先检查实例并tconn，不要重装。10000被百度网盘使用，不停该服务。
虚拟化、用户实名认证、SDK许可和首次输入法设置已完成；不要重复注册或自动接受新弹窗。
构建自动复制到D盘新英文路径，避开Hvigor中文路径限制；工具和缓存继续放D盘。

```powershell
.venv/Scripts/python.exe -m hongqian doctor
$env:HONGQIAN_LISTENER_APK='artifacts/listener-apk-20261105/build-first/listener-counter.apk'
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe scripts/verify_host_semantics.py --out artifacts/new-host-run
```

真实案例使用scripts/verify_apk_case.py（见案例README）。它分别记录转换、主机、构建和
模拟器；不走旧四样例专用record-emulator。输出目录必须新建，不覆盖失败或伪造阶段状态。

## GitHub与下一阶段

https://github.com/WaveUpperMan/HongQian 为私有仓库，main跟踪origin/main。
2026-11-11现场核验写权限账号为所有者WaveUpperMan和合作者KLUOSHEN。
凭据仅在Git Credential Manager；不写入日志、代码或聊天。GitHub连接器无私有访问时，
使用既有本机Git授权；不重新索要密码/token。协作流程见CONTRIBUTING.md。

首个真实 APK 案例和图形操作台均已完成。下一阶段建议先研究单页面应用的本地存储：选取带已知预期的 APK，先固定重启前后的读写结果，再扩展转换器和行为验收。多页面与状态恢复仍待研究。12月2日交接核对的详细记录见 [Antigravity 接手记录](records/2026-12-02/transfer-check.md)。
继续时优先核对本次证据和Git，不重复样本筛选、安装SDK或旧80步验证。
