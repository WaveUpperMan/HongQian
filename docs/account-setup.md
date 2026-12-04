# 华为个人开发者注册与实名认证

为本项目先准备个人开发者账号。使用队员本人已有华为账号或注册一个新账号。
开发者联盟官网：https://developer.huawei.com/consumer/cn/

1. 点击官网右上角登录；没有华为账号时选择注册，按页面提示完成手机号等验证。
2. 登录后点击头像下的“去认证”，或打开官方入口：
   https://developer.huawei.com/consumer/cn/verified/enrollment
3. 开发者类型选择“个人开发者”。
4. 选择页面提供的认证方式。官方推荐人脸识别认证。
5. 获取人脸验证二维码；可用普通手机的微信或华为浏览器扫码，按官方页面要求
   完成身份信息和人脸验证，不要求先持有鸿蒙设备。
6. 验证通过后回电脑补充资料，阅读并确认开发者服务协议，完成认证。
7. 以官网显示“个人开发者 / 已实名认证”的状态为准。

密码、短信验证码、身份证号码、照片及人脸验证由账号持有人直接在华为页面操作。
严禁将这些敏感凭据写入代码仓库、提交材料或日志文件。

认证后进入官网下载中心，选择 Windows x64 的 DevEco Studio 或 Command Line Tools。
本机优先安装到D盘，例如 D:/HarmonyTools；SDK与缓存也选择D盘。
随后按实际安装SDK配置生成工程，完成最小工程编译，再配置调试签名和设备测试。

官方核对来源（2026-11-01读取）：

- https://developer.huawei.com/consumer/cn/doc/doccenter-getting-started/hdc-idrna-process-0000002752918501.md
- https://developer.huawei.com/consumer/cn/doc/doccenter-getting-started/hdc-idrna-facial-0000002752798601.md
- https://developer.huawei.com/consumer/cn/download/
