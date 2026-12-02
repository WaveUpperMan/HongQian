# Rule of Three 1.0.1 — 外部开源 APK 参考与独立行为预期

- 应用名：Rule of Three（`de.steinpfeffer.rdt`），版本 `1.0.1`（`versionCode=1`）
- 许可：Apache-2.0（上游 `LICENSE` 副本见 [UPSTREAM-LICENSE.txt](UPSTREAM-LICENSE.txt)）
- 上游仓库：<https://github.com/jufickel/rdt>（tag `v1.0.1`，commit `2be9689d45320284b895841f7d967a96dd106db0`）
- 发行 APK 来源：F-Droid Archive 官方签名构建 <https://f-droid.org/archive/de.steinpfeffer.rdt_1.apk>
- APK 大小与哈希：`23,895` 字节，SHA-256 `b24ceb8f12ab00ba125a565cc01368f8f973035d019fedab50c97b15f2709629`
- 签名复核：`apksigner verify --verbose --print-certs` 通过 v1 JAR 签名校验，F-Droid 证书 SHA-256 `e79b2696bfbd0e69a7ef3668401a5611ae389c3478bdcbe2c5d9f8b7824c90a8`

## 边界说明

- 本目录中的 `case.json`、`build_reference.py`、`ui-oracle.json` 属于**独立测试参考预期**；转换器只接收原始 APK 路径，不读取上游源码或预期文件。
- 行为预期由未修改 APK 的新解包 JADX Java 文件（`MainActivity.java`、`RuleOfThreeCalculator.java`、`R.java`）在 JDK 21（`Locale.US`）下编译并运行于最小 Android UI 桩中独立冻结，绝不经由鸿迁 IR 生成。
- 原始第三方 APK 仅保存在本机 `D:\HarmonyTools\external-candidates\20261202\rdt-v1\de.steinpfeffer.rdt_1.apk`，不提交至 Git 仓库。
