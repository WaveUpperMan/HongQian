# GitHub私有仓库变更

日期：2026-11-03（Asia/Shanghai）。根据竞赛阶段保密需要，本团队将 HongQian 仓库由公开调整为私有，仅所有者与受邀协作者可访问与修改。

- 仓库：WaveUpperMan/HongQian，GitHub ID 1443167065。
- 使用现有Git Credential Manager授权调用官方REST接口，先核对登录身份、仓库ID和admin权限。
- PATCH /repos/WaveUpperMan/HongQian，载荷仅为 `private: true`，HTTP 200。
- 重新GET核验 `private=true`、`visibility=private`、默认分支main。
- 变更前后协作者权限一致；当前已加入的账户只有所有者WaveUpperMan（admin/write）。
  没有擅自邀请、删除或调整任何成员；合作者需接受邀请后才能访问与按分配权限修改。
- 原始请求方法、目标、状态码、起止时间和前后结果保存在
  `artifacts/github-private-20261103/change-v1/`；命令执行退出0，未记录凭据内容。
- 同步更新README与AI使用记录，保留此前公开发布与CI的历史回执。

本次只修改GitHub可见性和说明文档，没有代码变更，不重跑主机/设备测试。
GitHub连接工具没有可见性修改接口，因此使用标准官方REST API，没有浏览器权限绕过。
