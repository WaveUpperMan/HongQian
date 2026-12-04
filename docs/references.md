# 工具与参考资料

工具文件保存在被Git忽略的tools目录，未作为本队原创代码分发。

| 依赖/参考 | 用途 | 上游 |
|---|---|---|
| JADX 1.5.6 | APK资源解码与DEX反编译 | https://github.com/skylot/jadx |
| javalang 0.13.0 | Java AST解析 | https://github.com/c2nes/javalang |
| six 1.17.0 | javalang运行依赖 | https://github.com/benjaminp/six |
| Android Build Tools 36.0.0 / Platform 35 r02 | 自有APK样例构建 | https://developer.android.com/tools/releases/build-tools |
| JDK 21 | javac、D8宿主、Java语义对照 | 本机已安装的Eclipse Adoptium |
| ArkCompiler | 理解当前ArkTS编译链 | https://github.com/openharmony/arkcompiler_ets_runtime/blob/master/docs/overview.md |
| DevEco Studio自动签名 | 下一阶段部署 | https://developer.huawei.com/consumer/cn/doc/doccenter-deveco-studio/ide-signing-auto.md |
| 本地真机运行 | 下一阶段设备验收 | https://developer.huawei.com/consumer/cn/doc/doccenter-deveco-studio/ide-run-device.md |
| 模拟器与真机差异 | 限定测评结论 | https://developer.huawei.com/consumer/cn/doc/doccenter-deveco-studio/ide-emulator-specification.md |
| OpenHarmony UITest CLI源码 | 核对输入、点击及硬件键盘事件语义 | https://github.com/openharmony/testfwk_arkxtest/blob/master/uitest/input/ui_input.cpp |
| OpenHarmony bm工具 | 核对安装错误及系统账号就绪问题 | https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/tools/bm-tool.md |
| Push Kit端云流程 | 说明服务端依赖边界 | https://developer.huawei.com/consumer/cn/doc/doccenter-capabilities/push-server-intro.md |
| CodeArts Android改造实践 | 已有源码迁移路线 | https://support.huaweicloud.com/bestpractice-codeartsagent/codeartsagent_bp_0051.html |
| HMOS Migrator预印本，2026-10-23 | 已有迁移与回放验证研究 | https://arxiv.org/abs/2610.33197 |
| Power Calculator 0.1（MIT） | 外部真实 APK 独立验证样本 1（不随 Git 分发） | https://github.com/d-s-h/Power-Calculator |
| ND Filter 1.0（Apache-2.0） | 外部真实 APK 独立验证样本 2（F-Droid Archive，不随 Git 分发） | https://github.com/nciric/NDFilter |
| Rule of Three 1.0.1（Apache-2.0） | 外部真实 APK 独立验证样本 3（F-Droid Archive，不随 Git 分发） | https://github.com/jufickel/rdt |
| anDOF 1.3（GPL-3.0-only） | 外部真实多页面 APK 独立验证样本 4（3 Activity，F-Droid Archive，不随 Git 分发） | https://sourceforge.net/p/andof/code |
| Block'Buster 1.6（MIT） | 外部真实 Android 15 现代可玩游戏验证样本 5（`@kit.ArkWeb` + `rawfile/`，F-Droid Main，不随 Git 分发） | https://github.com/asafonov/blockbuster.apk |
| Accelerrace 1.6（MIT） | 外部现代 WebView + `WebChromeClient` / `SensorManager` 失闭拒绝与分层脚手架对照样本（F-Droid Main，不随 Git 分发） | https://github.com/asafonov/accelerace.apk |
| Arcaea 7.3.1c（本地测试闭源商业 APK） | 2.06 GB 商业 C++ 3D 音游压力测试样本（仅用于流式深度二进制分析与 `hybrid_scaffold` 编译/看板验证，绝不进入 Git 或证据包） | 团队本地测试样本，未再分发 |

生成模板使用基本官方工程结构与公开API，已有实际官方SDK的未签名HAP构建证据，
各样例的当前结果见验证快照和其独立构建报告。模拟器与真机验证另行统计。
本队贡献范围为自有分析/语义转换代码、支持边界、生成器与验证设计，不包括上述工具。

工具下载的URL、算法和校验值见scripts/bootstrap_tools.py及运行生成的tools/tool-lock.json。
后续引入外部代码时，应在具体位置与本表同时补充来源、许可和使用目的。
