# 参与鸿迁开发

先读 [HANDOFF.md](HANDOFF.md)、[AGENTS.md](AGENTS.md)、[支持范围](docs/support-matrix.md)
和 [IR 契约](docs/ir-contract.md)。当前目标是取得首个真实外部开源APK案例，已有环境和旧证据请继续使用。

## 开发与提交

1. 克隆本仓库，在自己的功能分支工作，例如 `feat/real-apk-case`、`fix/listener-scope`。
2. 新电脑按 README 的重建步骤准备环境。已有本地环境直接使用 `.venv/Scripts/python.exe`。
3. 每个改动对应一个明确问题，运行相关测试及全套 `python -m pytest -q`，通过 Pull Request 合并。
4. 修改能力边界时同步 README、支持矩阵、IR契约和交接文件；提交信息注明AI辅助。
5. 在 `records/YYYY-MM-DD/` 记录目的、命令、退出码、失败、修复和实际结论。

Windows示例（在项目根目录）：

```powershell
git switch -c feat/my-change
.\.venv\Scripts\python.exe scripts\run_recorded.py --out artifacts\my-new-check -- .\.venv\Scripts\python.exe -m pytest -q
git add src tests docs records
git commit -m "feat: describe the concrete change (AI-assisted)"
git push -u origin feat/my-change
```

当前仓库为私有。成员须先接受所有者在GitHub Settings → Collaborators发出的邀请，
具有写权限后可直接推送功能分支并发PR。未受邀用户不能访问此私有仓库。
成员账号未提供前不代填、不共享账号密码。
建议分工为转换引擎、验证与证据、操作台与展示，任务先通过Issue认领，避免同时改同一文件。

## APK与验证

转换器只读取APK及其新解码结果。上游Android源码和测试预期属于独立验证材料，
不得作为转换输入、不得按包名套模板、不得删改真实应用业务来凑通过。
未知行为必须阻塞。真实样本需记录来源、版本/commit、许可、APK哈希和原始失败批次。

区分项目生成、HAP编译、签名、安装、主机语义检查、模拟器和物理设备比较。
GitHub Actions的Windows主机检查不安装鸿蒙SDK、不签名、不运行模拟器。
SDK/HAP和设备验证按 [toolchain.md](docs/toolchain.md) 在有授权的本地环境运行并留痕。

不提交 `.env`、token、密码、私钥、设备证书、APK/HAP、SDK、缓存、个人文档或原比赛PDF。
证据大文件在本地保持原样，通过记录中的路径与SHA-256索引复查；正式共享证据包另行确认内容和许可。

## 许可与AI说明

自有代码遵循 [Apache-2.0](LICENSE)，自撰docs文档遵循 [文档许可](docs/LICENSE.md)。
引入第三方代码需保留原许可与署名并更新NOTICE/参考来源。
AI生成或修改内容需在 [AI使用记录](docs/ai-use-log.md) 说明范围，不能声称全部为人工独立完成。
