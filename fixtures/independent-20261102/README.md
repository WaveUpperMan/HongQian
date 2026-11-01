# 已揭示的独立测试语料

两例最初由未读取转换器/旧样例业务源码的独立AI作者制作。基线首次转换均失败，
结果先封存后才揭示源码与oracle。这里保存揭示后的源码及预期，供队员复查和重建。
后续使用这些已知源码重跑是回归测试，不能再称为新的盲测。

转换器不读取本目录；验证脚本先在独立子进程中以APK为唯一输入转换，再读取oracle。
原始不可变APK、首轮失败及作者/JVM证明留在当日证据包，不用重建APK的哈希替代原哈希。

```powershell
.\.venv\Scripts\python.exe scripts\build_challenge_apks.py --out D:/HarmonyTools/challenge-rebuild/new-run
.\.venv\Scripts\python.exe scripts\validate_sealed_challenges.py --manifest D:/HarmonyTools/challenge-rebuild/new-run/manifest.json --oracle fixtures/independent-20261102/oracle.json --out D:/HarmonyTools/evaluation/new-run --emulator
```

需要先完成bootstrap_tools.py和安装鸿蒙SDK。新Android测试签名会改变APK哈希，
它只是公开测试密钥，与鸿蒙开发者签名无关。
