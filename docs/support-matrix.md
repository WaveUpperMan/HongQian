# 当前受限原型支持范围

这里的“通过”表示当前语法与依赖分析没有发现阻塞，并非整个应用已等价迁移。

| 方面 | 实现范围 | 未覆盖部分 |
|---|---|---|
| 输入 | 单 APK、单 DEX、单个直接继承 android.app.Activity 的类 | splits、multidex、AndroidX/Compose、加壳、动态加载 |
| UI | LinearLayout 行/列、TextView、Button、EditText、基础字符串 | 自定义 View、完整布局尺寸和主题、图片、富文本交互 |
| 事件 | XML android:onClick；onCreate顶层一次性注册匿名View.OnClickListener、单个public void onClick(View) | 条件/嵌套/动态替换监听器、View参数使用、接口实现、lambda、异步回调 |
| 字段 | int 和非 null String，常量初值 | 对象图、数组、static、复杂构造和类初始化 |
| 计算 | int32 加减乘除余、比较、简单 if、字符串拼接 | 浮点、long、循环、异常捕获、复杂方法调用 |
| 输入输出 | 字段、启动阶段顶层局部变量或直接类型转换findViewById控件读写；匿名回调可捕获不重绑局部控件；getText().toString、String.valueOf、Integer.parseInt、setText(CharSequence) | 控件重绑、任意对象接收者、回调内局部声明、setText(int资源ID)、格式化、复杂文本方法 |
| 生命周期 | 首次创建的 UI 绑定和支持范围内初始化 | 多页面、进后台、旋转、进程死亡后的状态恢复 |
| 后台与推送 | 检测 Manifest Service/Receiver/Provider 等并阻塞 | 不生成后台保活或服务端推送迁移实现 |
| 原生依赖 | 检测 APK 中的 .so 并阻塞 | JNI、Android ABI/libc 适配 |
| 鸿蒙输出 | ArkTS/ArkUI 工程、资源与配置；实际SDK编译的unsigned HAP；四自建样例模拟器安装/交互 | 开发者签名、物理真机、跨平台设备行为对照未验收 |

Java `int` 采用32位有符号溢出、向零截断除法、同符号规则的余数。
`Integer.parseInt` 不会把空格、空字符串、十六进制文本静默变成数字。
解析数字字符按JDK21的BMP Character.digit(char,10)参考行为处理，包括全角与阿拉伯数字；
按UTF-16字符语义拒绝辅助平面的数学数字。Java/Node/Python主机对照已验证，不代表
已在每个Android版本的Unicode数据库上逐一运行。
异常在主机测试中应显式暴露；真实设备上的异常表现仍需验证。

匿名监听器扩展通过37项新增解码Java/IR主机测试，全套202项本地测试通过。
此扩展尚无真实动态监听器APK、HAP编译和模拟器证据；下述旧模拟器结果不覆盖它。

模拟器已实际验证计数、复位、文本回显及输入变化不提前更新结果、int32加法溢出。
独立AI语料另验证中文、emoji、空输入及长序列，80个模拟器状态检查通过。
这不覆盖完整生命周期、异常崩溃表现、所有输入法行为或物理设备性能。

转换器会拒绝未知业务语句，不允许静默丢掉调用后仍报告成功。
当前分析并不证明动态代码不存在，未识别出的复杂 Android 行为仍是研究限制。
原四样例为项目自建；另有两个独立AI封存样例在首次失败、揭示并修复后通过，
不能称为人工盲测。真实外部Fossify Calculator因Android原生库阻塞，没有外部真实应用迁移成功记录。
