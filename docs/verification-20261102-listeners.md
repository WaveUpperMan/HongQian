# 2026-11-02 匿名点击监听器续接验证

本轮从6723172恢复，先核对交接、Git与旧证据。旧包完整性审计见
[handoff-audit.json](../records/2026-11-02/handoff-audit.json)，它是保存证据的重新核验，不是新设备运行。

新增onCreate顶层的匿名Button监听器和稳定局部控件捕获，恢复逻辑仍只依据APK解码内容。
XML与匿名点击统一生成IR handler；回调在点击时执行，注册时不执行业务语句。
非标准监听器、额外匿名成员、条件或嵌套注册、替换绑定和未知作用域行为继续阻塞。

| 检查 | 实际结果 | 范围 |
|---|---|---|
| 续接基线 | 165 passed in 9.74s | 本地主机 |
| 新增测试 | 37项 | 解码Java/IR，不是外部真实APK |
| 扩展后全套 | 202 passed in 10.16s | 本地主机 |
| 发布前独立复审 | 202 passed in 9.98s，diff检查通过 | 本地主机与只读代码审阅 |
| 动态监听器真实APK→HAP | 未运行 | 尚不能宣称此链路通过 |
| 动态监听器模拟器 | 未运行 | 旧80步不覆盖本扩展 |
| 外部真实应用成功案例 | 0 | 候选筛选中，未改业务凑通过 |

原始日志位于artifacts/real-apk-20261102/listener-dev-first、listener-dev-final和
artifacts/github-publish-20261102/tests-v1。首轮两个测试因使用错误控件ID失败，
修正后另起新批次，保留失败。详细工作记录见
[real-apk-work-log.md](../records/2026-11-02/real-apk-work-log.md)。

SDK编译、签名、Android设备、鸿蒙物理设备及双端行为比较均没有新增验收结论。
