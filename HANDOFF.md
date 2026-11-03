# 新聊天交接入口

更新于2026-11-02。用于在同一本地项目中恢复工作；先读本文件，再核对Git和证据，
不要求新聊天凭空拥有旧对话的完整记忆。开发目标和留痕要求继续沿用。

## 用户与方向

- 用户参加父目录比赛文件中的鸿蒙操作系统专项，赛道允许按技术方案自由发挥，
  没有另行分配的正式具体赛题。团队3人，编程基础弱，希望AI持续协助。
- 项目为“鸿迁 HongQian”：APK输入的受限Android→原生鸿蒙迁移与行为验证工具。
  不读取原始Android工程作为转换输入，不按包名手写模板，不承诺任意APK通用等价迁移。
- 用户明确要求一切留痕，方便队员查看和比赛提交。失败/修复分批保存，不能覆盖旧失败，
  必须记录命令、退出码、版本、哈希、源码与预期隔离、AI贡献及Git提交。
- 账号已由用户完成华为开发者实名认证；没有专门鸿蒙设备。SDK、模拟器和首次输入法
  设置已处理，不能把环境搭建当成尚未开始。账号密码和私钥不进入代码或聊天。

## 已做出的东西

可用的是Python命令行迁移引擎，尚无图形操作台。支持小型单Activity传统Java/View子集：
XML行/列、文字/按钮/输入框、XML点击、状态字段、条件和int32运算、字符串及输入输出。
已支持绑定字段或内联类型转换findViewById的控件接收者，恢复逻辑后生成ArkTS/ArkUI工程，
由真实HarmonyOS SDK构建HAP，在模拟器实际执行交互。

- 代码里程碑提交：e961a3eb3ba3dede43c0056b1b30eeb956e8ec36；最新Git状态以现场核对为准。
- 原3类自建样例+1变体：4份HAP、17个模拟器状态检查通过。
- 独立AI作者封存的2个新应用：冻结基线首轮0/2，揭示后修复通用解析缺口；
  原始JVM类80快照、转换后IR80快照、鸿蒙模拟器80界面状态均通过。
- 本地自动化测试165项通过，原七组JVM/Node主机对照通过。
- 源码重建2份新APK及80个主机快照通过，重建属于已知语料回归，不是新的盲测。
- 真实外部Fossify Calculator 1.4.0含4种ABI原生库，明确阻塞、无HAP。
  当前没有真实外部应用迁移成功案例，也没有队员人工盲测通过结论。
- JNI、多DEX、未知业务语句/类型、未实现生命周期/权限约束等应阻塞。
  开发者签名、物理真机、安卓/鸿蒙双端设备等价仍未完成。

## 先读这些文件

1. AGENTS.md、README.md。
2. docs/support-matrix.md、docs/ir-contract.md：支持边界与IR契约。
3. docs/verification-20261102.md、records/2026-11-02/work-log.md、records/2026-11-02/evidence-index.json。
   本次续接见records/2026-11-02/real-apk-work-log.md、handoff-audit.json和github-publish.md。
4. docs/toolchain.md、docs/ai-use-log.md；正式提交前重读父目录两份原始比赛PDF。

里程碑证据包：output/deliverables/HongQian-20261102-evidence.zip，约8.1MB，
1260个文件已逐一重读校验。摘要见同名.zip.receipt.json；包对应e961a3e的代码与证据，
后续交接文档修改另有Git提交，不改写该旧包。原始材料在artifacts/evidence-20261102，
截图入口为该目录index.md；完整逐字AI交互以原聊天为原始记录。

## 本机环境与命令

项目目录：D:/2026年操作系统设计赛-华东区域赛-鸿蒙操作系统专项赛道/HongQian。
使用项目.venv/Scripts/python.exe，系统python可能是商店占位符。
DevEco Studio安装在D:/HarmonyTools/DevEco Studio，SDK包26.0.0.105（API26）。
模拟器HongQian_API26，镜像包7.0.0.107，Guest报告OpenHarmony-7.0.0.105，二者原样记录。
镜像/实例分别在D:/HarmonyTools/Emulator/images、instances；HDC目标127.0.0.1:10001。
10000曾被百度网盘占用，保留该服务。虚拟化已启用并重启验证，当前运行状态要现场查询。
构建缓存和副本放D盘；Hvigor拒绝中文工程路径，build命令自动复制到新英文目录。

```powershell
.\.venv\Scripts\python.exe -m hongqian --help
.\.venv\Scripts\python.exe -m hongqian doctor
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\verify_host_semantics.py
```

分析/转换/构建：inspect、analyze、convert、build；详细参数看CLI帮助。
原四样例模拟器验证：scripts/verify_harmony_emulator.py。
独立语料重建/完整验证：scripts/build_challenge_apks.py、validate_sealed_challenges.py；
示例在fixtures/independent-20261102/README.md。
打包留痕：scripts/package_evidence.py；始终使用新的输出目录。

## 下一阶段

用户询问下一步后，本聊天建议先完成一个真实开源APK的主要功能迁移：
选择轻量、开源、单页面应用，扩展常见动态点击事件等通用能力；
随后做拖入APK、展示迁移问题、一键构建与运行结果的图形操作台；再扩展本地存储、
多页面和状态恢复。尚未选定具体真实应用，尚无图形界面。
续接中已实现onCreate顶层一次性匿名View.OnClickListener与稳定局部控件捕获，
全套202项本地测试通过；新增37项只验证解码Java/IR，尚无此扩展的真实APK/HAP/模拟器证据。
用户随后要求优先开源到本人GitHub并方便团队协作；发布状态见上述github-publish.md。
从这一步衔接，先盘点并选定可审计的真实样本，不重复从零做账户注册、SDK安装或旧样例。
如果用户在新聊天提出不同目标，以新指令为准。

## GitHub协作入口（2026-11-03）

仓库为https://github.com/WaveUpperMan/HongQian ，本地main跟踪origin/main。
用户于2026-11-03要求改为私有，已核验private=true；当前已加入的成员只有所有者WaveUpperMan。
合作者需经所有者邀请后才能访问和按分配权限修改，记录见records/2026-11-03/github-visibility.md。
首次已推送完整6提交；502e850对应代码的GitHub Windows CI实际202项测试与7组主机对照通过。
发布回执见records/2026-11-03/github-publish.md，团队流程见CONTRIBUTING.md。
凭据由系统Git Credential Manager保存，不进入仓库。没有新增真实APK迁移或设备验收结论。
