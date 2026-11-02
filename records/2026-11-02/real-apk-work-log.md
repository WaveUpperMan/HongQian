# 真实开源 APK 案例续接记录

日期：2026-11-02（Asia/Shanghai）。目标：从既有环境继续，完成首个真实开源 APK 的受限迁移案例。

## 续接基线

- 用户要求先读 HANDOFF.md、AGENTS.md，核对 Git、工作日志、验证记录；全部留痕，不重搭环境。
- 已读交接、项目规则、README、支持矩阵、IR 契约、11月2日验证与工作日志、工具链及 AI 使用记录。
- 开始时 Git 工作区干净，HEAD 为 `6723172`；代码里程碑为 `e961a3e`。
- `evidence-index.json` 实际位于 `records/2026-11-02/`，首次按交接简称在根目录读取失败；随即找到并读取实际文件。旧文件不覆盖。
- 现场 doctor：项目 Python 3.13.1、JADX 1.5.6、JDK 21、已有 DevEco 与 SDK 均可检测；HDC 列出 `127.0.0.1:10001`。没有重装/重建环境。
- 先前 165 测试、80 主机/80 模拟器快照是旧里程碑记录，独立做完整性核验后才引用；本轮结果另行登记。
- 两个 AI 子任务并行筛选真实上游应用，一个子任务只读核验旧证据；不把筛选、源码审阅或负例称作迁移成功。

## 留痕方式

新增 `scripts/run_recorded.py`，运行单条命令时记录 argv、cwd、UTC 起止、退出码、Git 状态、原始 stdout/stderr 及日志 SHA-256。
输出目录必须新建；失败保留原位，后续修复另起目录。初始化只读命令保留于本聊天，现场状态另有基线快照。
后续原始证据使用 `artifacts/real-apk-20261102/` 与 D 盘英文运行目录，不改写旧批次。

## 当前进度

旧证据只读审计已完成：ZIP 1,260份清单文件完整，74份源码与e961a3e内容一致
（16份仅换行差异）；80步/400控件文本/80截图/两HAP哈希均通过。
机器结果见 `handoff-audit.json` 与 `artifacts/real-apk-20261102/handoff-audit-v1/`。

本轮基线重新运行165项通过（9.74s）。源码和环境没有从零重搭。

## 通用点击事件扩展

- 新增受限匿名View.OnClickListener，onCreate顶层一次性绑定Button；捕获稳定局部控件，
  支持JADX的OuterActivity.this字段写法。没有按真实应用包名提供模板。
- 对条件/嵌套注册、动态替换、XML冲突、匿名额外成员、构造参数/泛型、回调参数使用、
  作用域遮蔽、控件重绑和未知行为明确阻塞。
- 新增37项解码Java/IR主机测试。首轮2个测试误把handler名当控件ID失败，
  修正测试后使用新目录，保留listener-dev-first原始失败。
- 全套202项通过（listener-dev-final，10.16s）；发布前独立复审再次202项通过（9.98s），
  `artifacts/github-publish-20261102/tests-v1/`保留原始命令与退出码。
- 此扩展尚无真实动态监听器APK、HAP编译或模拟器证据，不能套用旧80步结论。

## 外部样本筛选与用户转向

并行检查GitHub/F-Droid来源及许可，候选保存在D:/HarmonyTools/external-candidates/。
Parul-Prakriti/Tally-Counter依赖AppCompat与ConstraintLayout；Loyola clickcounter含模型、
状态保存、声音与菜单；MCounter多Activity；Court-Counter继承AppCompatActivity。
其他轻量候选也仍有持久化、自定义View或复杂表达式。未删改上游业务，不冒称已迁移。
筛选期间部分AI子任务额度中断，主代理接管；匿名监听器代码重新独立审阅并跑全套测试。

用户随后要求先将项目放到本人GitHub开源并方便团队协作。已暂停真实样本筛选，
外部真实成功案例仍为0；发布工作单独记录于 `github-publish.md`。
