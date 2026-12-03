"use strict";
const $ = (id) => document.getElementById(id);
const stages = {
  inspect: "APK 预检",
  convert: "生成工程",
  build: "构建 HAP",
  install: "模拟器安装",
  launch: "应用启动",
};
const states = {
  pending: "未执行",
  queued: "排队中",
  running: "执行中",
  passed: "已完成",
  blocked: "已阻塞",
  failed: "失败",
  interrupted: "已中断",
};
const labels = {
  inspection: "APK 预检报告",
  conversion: "工程生成报告",
  ir: "迁移 IR",
  audit: "分层迁移审计 JSON",
  audit_md: "分层迁移审计报告",
  contracts: "OS 运行时契约 JSON",
  contracts_md: "OS 运行时契约报告",
  project: "下载鸿蒙工程",
  hap: "下载 HAP",
  build: "构建报告",
  launch: "启动记录",
  layout: "启动布局",
  record: "任务记录",
  events: "阶段时间线",
  hdc: "设备命令",
  command: "命令与退出码",
  stdout: "标准输出",
  stderr: "错误输出",
};
function formatSize(bytes) {
  if (bytes >= 1024 * 1024 * 1024) {
    return (bytes / (1024 * 1024 * 1024)).toLocaleString("zh-CN", { maximumFractionDigits: 2 }) + " GiB";
  }
  if (bytes >= 1024 * 1024) {
    return (bytes / (1024 * 1024)).toLocaleString("zh-CN", { maximumFractionDigits: 2 }) + " MiB";
  }
  return (bytes / 1024).toLocaleString("zh-CN", { maximumFractionDigits: 1 }) + " KiB";
}
function selectedMode() {
  const checked = document.querySelector('input[name="mode"]:checked');
  return checked ? checked.value : "strict";
}
let generation = 0,
  busyUpload = false,
  historyKey = "",
  detailKey = "";
function el(tag, text, css) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (css) node.className = css;
  return node;
}
function error(text = "") {
  $("error").textContent = text;
  $("error").hidden = !text;
}
async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "无法读取工作区。");
  return data;
}
const selected = () => location.hash.slice(1);
const fileURL = (id, key) => "/api/runs/" + id + "/files/" + key;
function drawHistory(items) {
  const key = JSON.stringify([selected(), items]);
  if (key === historyKey) return;
  historyKey = key;
  $("history").replaceChildren();
  if (!items.length) $("history").append(el("p", "还没有迁移记录", "empty"));
  for (const item of items) {
    const btn = el("button", undefined, "history-item");
    btn.type = "button";
    btn.dataset.runId = item.id;
    const time = new Date(item.created).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
    btn.title = item.name + " · " + new Date(item.created).toLocaleString("zh-CN");
    btn.setAttribute("aria-current", String(item.id === selected()));
    btn.append(el("strong", item.name), el("small", time + " · " + stages[item.stage] + " · " + states[item.status]));
    btn.onclick = () => {
      location.hash = item.id;
    };
    $("history").append(btn);
  }
}
function draw(run) {
  const key = JSON.stringify(run);
  if (key === detailKey) return;
  detailKey = key;
  $("name").textContent = run.name;
  $("meta").textContent =
    new Date(run.created).toLocaleString("zh-CN") +
    "　·　" +
    formatSize(run.size) +
    "　·　" +
    (run.mode === "hybrid" ? "全面分层 (Hybrid)" : "严格等价 (Strict)");
  const state = run.stages[run.stage];
  $("badge").textContent = stages[run.stage] + " · " + states[state];
  $("badge").dataset.tone = ["failed", "blocked", "interrupted"].includes(state)
    ? "bad"
    : state === "passed"
      ? "good"
      : "neutral";
  $("steps").replaceChildren();
  for (const [stage, title] of Object.entries(stages)) {
    const node = el("li", undefined, "step");
    node.dataset.status = run.stages[stage];
    node.append(el("b", title), el("small", states[run.stages[stage]]));
    $("steps").append(node);
  }
  $("notice").replaceChildren();
  if (run.error) $("notice").append(el("div", run.error, "message"));
  for (const d of run.diagnostics) {
    const msg = el("div", undefined, "message");
    const friendly = {
      COSMETIC_LAYOUT_ONLY: "布局提示",
      INSTANCE_STATE_COLD_START_ONLY: "状态恢复范围提示",
      LOCALE_US_DECIMAL_FORMAT: "小数格式区域提示",
      DEFAULT_RESOURCE_CONFIG_ONLY: "默认资源配置提示",
      INTENT_STRING_EXTRA_EMPTY_DEFAULT: "页面字符串参数默认值提示",
      EMPTY_OPTIONS_MENU_IGNORED: "空菜单回调提示",
      COSMETIC_IMAGE_IGNORED: "静态装饰图省略提示",
      TOAST_DISPLAY_APPROXIMATED: "Toast 提示映射说明",
      EXTERNAL_VIEW_INTENT_UNVERIFIED: "外部网页 Intent 提示",
      LIST_TEXT_FILTER_IGNORED: "列表键盘过滤提示",
      SINGLE_INSTANCE_SECONDARY_APPROXIMATED: "次级页面单实例替换提示",
      CUSTOM_INTENT_FILTER_IGNORED: "次级页面自定义 IntentFilter 提示",
      WEBVIEW_EMBEDDED_RUNTIME: "ArkWeb 本地 Web 运行时说明",
      WEBVIEW_SETTINGS_APPROXIMATED: "WebSettings 辅助参数近似说明",
      HYBRID_SCAFFOLD_NOT_EQUIVALENT: "全面分层脚手架边界声明（非等价移植）",
      APK_SIZE_LIMIT: "超过严格模式 100 MiB 上限",
      JNI_NATIVE_LIBS: "含 Android 原生库",
      MULTIDEX: "包含多个 DEX",
      UNSUPPORTED_OR_INVALID: "当前转换范围暂不支持此用法",
    };
    const detail = {
      COSMETIC_LAYOUT_ONLY: "已生成基本控件。像素布局、主题、输入法和无障碍效果仍待核验。",
      INSTANCE_STATE_COLD_START_ONLY: "已解析受限的 Bundle 状态保存/恢复分支；鸿蒙侧仅验证冷启动的本地存储持久化，不含配置变更恢复。",
      LOCALE_US_DECIMAL_FORMAT: "受限小数格式化采用 US 区域点号小数与千分位逗号，不包含按系统区域切换分隔符。",
      INTENT_STRING_EXTRA_EMPTY_DEFAULT: "显式 Intent 缺失字符串参数时按空字符串处理，不返回 Java null。",
      EMPTY_OPTIONS_MENU_IGNORED: "已识别仅返回布尔常量的空 onCreateOptionsMenu 回调，未展开实际菜单项。",
      COSMETIC_IMAGE_IGNORED: "已省略无事件监听且无 Java 绑定的纯装饰性 ImageView。",
      TOAST_DISPLAY_APPROXIMATED: "Android Toast 提示已映射为鸿蒙 promptAction.showToast，静态布局快照不断言瞬时弹层。",
      EXTERNAL_VIEW_INTENT_UNVERIFIED: "外部 http(s) 网页 ACTION_VIEW Intent 已映射为鸿蒙 ohos.want.action.viewData，封闭模拟器环境未做真浏览器外跳验收。",
      LIST_TEXT_FILTER_IGNORED: "已忽略 Android ListView.setTextFilterEnabled 键盘输入过滤提示。",
      SINGLE_INSTANCE_SECONDARY_APPROXIMATED: "已核验次级页面 singleInstance 仅经 startActivity+finish 进出且无 onNewIntent，近似映射为鸿蒙 router.replaceUrl。",
      CUSTOM_INTENT_FILTER_IGNORED: "已忽略次级页面非启动器自定义 DEFAULT IntentFilter 的外部导出声明，应用内显式页面跳转已正常迁移。",
      WEBVIEW_EMBEDDED_RUNTIME: "已将本地 assets/ WebView 宿主迁移为鸿蒙 @kit.ArkWeb (Web + resources/rawfile)；页面内 HTML/CSS/JS 运行在 ArkWeb 引擎中，不由宿主机 Java IR 解释器断言。",
      WEBVIEW_SETTINGS_APPROXIMATED: "部分 Android WebSettings 缩放/缓存辅助参数由鸿蒙 ArkWeb 默认配置近似。",
      HYBRID_SCAFFOLD_NOT_EQUIVALENT: "已生成可编译的鸿蒙 Stage 模型 ArkUI 导航框架与 NDK CMake/C++ 桥接脚手架；商业原生 .so 与第三方 SDK 业务代码不包含等价运行实现。",
      APK_SIZE_LIMIT: "超过严格模式 100 MiB 上限，可切换「全面分层模式 (Hybrid)」进行流式 GB 级深度分析与工程生成。",
      JNI_NATIVE_LIBS: "包内的 Android 原生库需要单独移植和编译（Hybrid 模式可自动生成 ELF/JNI 审计与 NDK CMake 脚手架）。",
      MULTIDEX: "严格模式当前仅支持单 DEX；可切换 Hybrid 模式进行 MultiDEX 全量类与 API 映射审计。",
    };
    const componentPrefix = "Unsupported manifest components: ";
    let message = detail[d.code] || d.message;
    if (d.message.startsWith(componentPrefix)) {
      message = "清单声明了尚未支持的组件 " + d.message.slice(componentPrefix.length) + "。";
    }
    msg.append(el("strong", friendly[d.code] || d.code), el("span", message));
    $("notice").append(msg);
  }
  const modeDesc =
    run.migration_mode === "hybrid_scaffold"
      ? "全面分层脚手架（可编译 ArkUI + NDK 桥接，非等价实现）"
      : run.mode === "hybrid"
        ? "全面分层模式（优先严格转换，否则分层脚手架）"
        : "严格等价模式（受限确定性迁移）";
  $("mode-label").textContent = modeDesc;
  $("package").textContent = run.package || "尚未识别";
  $("hash").textContent = run.sha256;
  $("equiv-note").textContent =
    run.migration_mode === "hybrid_scaffold" ? "不适用（分层脚手架，非等价实现）" : "未执行";
  $("directory").textContent = run.directory;
  const ds = run.deep_summary;
  $("deep-panel").hidden = !ds;
  if (ds) {
    const metrics = $("deep-metrics");
    metrics.replaceChildren();
    const cards = [
      ["Activity / Service / Receiver / Provider", `${ds.activities} / ${ds.services} / ${ds.receivers} / ${ds.providers}`],
      ["声明权限数", String(ds.permissions)],
      ["MultiDEX / 总类 / 业务类", `${ds.dex_files} DEX · ${ds.total_classes} / ${ds.app_classes}`],
      ["ELF 原生库 (.so)", String(ds.native_libraries)],
      ["JNI Java_* 桥接函数", String(ds.jni_hooks)],
      ["ELF .dynsym ABI / Bionic 符号", `${ds.abi_symbols || 0} / ${ds.bionic_symbols || 0}`],
      ["识别原生引擎", ds.native_engines && ds.native_engines.length ? ds.native_engines.join(", ") : "无"],
    ];
    if (ds.compiled_native_so && ds.compiled_native_so.length) {
      cards.push(["已编入 HAP 原生 NDK .so", ds.compiled_native_so.join(", ")]);
    }
    for (const [k, v] of cards) {
      const card = el("div", undefined, "deep-card");
      card.append(el("small", k), el("strong", v));
      metrics.append(card);
    }
  }
  const files = $("files");
  files.replaceChildren();
  const details = el("details");
  details.append(el("summary", "查看命令与执行日志"));
  for (const k of run.files) {
    if (k === "screenshot") continue;
    const parts = k.split("_");
    const expanded = parts.length === 2 && Boolean(stages[parts[0]] && labels[parts[1]]);
    const link = el("a", expanded ? stages[parts[0]] + " · " + labels[parts[1]] : labels[k] || k, "file");
    link.href = fileURL(run.id, k);
    link.download = "";
    (expanded ? details : files).append(link);
  }
  if (details.childElementCount > 1) files.append(details);
  const act = run.actions[0];
  const button = $("action");
  button.hidden = !act;
  button.disabled = false;
  if (act) {
    button.textContent = {
      build: "构建 HAP",
      launch: run.stages.launch === "passed" ? "再次启动" : "在模拟器启动",
      analyze: "重新分析",
    }[act];
    button.onclick = async () => {
      button.disabled = true;
      error();
      try {
        await api("/api/runs/" + run.id + "/" + act, {
          method: "POST",
          headers: { "X-HongQian-Action": "local" },
        });
        await refresh();
      } catch (e) {
        error(e.message);
      } finally {
        button.disabled = false;
      }
    };
  }
  $("preview").hidden = !run.files.includes("screenshot");
  if (!$("preview").hidden) {
    const url = fileURL(run.id, "screenshot") + "?attempt=" + encodeURIComponent(run.attempt);
    $("image-link").href = url;
    $("screen").src = url;
  }
}
async function refresh() {
  const seq = ++generation,
    id = selected();
  try {
    const [history, run] = await Promise.all([
      api("/api/runs"),
      id ? api("/api/runs/" + encodeURIComponent(id)) : null,
    ]);
    if (seq !== generation || id !== selected()) return;
    drawHistory(history);
    $("import").hidden = !!run;
    $("detail").hidden = !run;
    if (run) draw(run);
    else detailKey = "";
  } catch (e) {
    if (seq === generation) error(e.message);
  }
}
async function upload(file) {
  if (!file || busyUpload) return;
  error();
  if (!/\.apk$/i.test(file.name) || !file.size || file.size > 100 * 1024 * 1024) {
    error("请选择单个有效大小的 .apk 文件（最大 100 MiB）。");
    return;
  }
  busyUpload = true;
  $("picker").disabled = true;
  $("upload").textContent = "正在读取 " + file.name + "…";
  try {
    const data = await api("/api/runs", {
      method: "POST",
      headers: {
        "Content-Type": "application/octet-stream",
        "X-HongQian-Action": "local",
        "X-HongQian-Mode": selectedMode(),
        "X-APK-Name": encodeURIComponent(file.name),
      },
      body: file,
    });
    location.hash = data.id;
  } catch (e) {
    error(e.message);
  } finally {
    busyUpload = false;
    $("picker").value = "";
    $("picker").disabled = false;
    $("upload").textContent = "";
  }
}
async function submitLocalPath() {
  if (busyUpload) return;
  const raw = ($("local-path").value || "").trim();
  error();
  if (!raw) {
    error("请输入本机 .apk 绝对路径。");
    return;
  }
  busyUpload = true;
  $("local-submit").disabled = true;
  $("upload").textContent = "正在流式校验本机 APK 哈希并启动分析…";
  try {
    const data = await api("/api/runs/local", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-HongQian-Action": "local",
      },
      body: JSON.stringify({ path: raw, mode: selectedMode() }),
    });
    $("local-path").value = "";
    location.hash = data.id;
  } catch (e) {
    error(e.message);
  } finally {
    busyUpload = false;
    $("local-submit").disabled = false;
    $("upload").textContent = "";
  }
}
$("local-submit").onclick = submitLocalPath;
$("local-path").addEventListener("keydown", (e) => {
  if (e.key === "Enter") submitLocalPath();
});
$("new").onclick = () => {
  if (selected()) location.hash = "";
  else $("picker").click();
};
$("picker").onchange = (e) => upload(e.target.files[0]);
for (const event of ["dragenter", "dragover"])
  $("drop").addEventListener(event, (e) => {
    e.preventDefault();
    $("drop").classList.add("over");
  });
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = (e) => {
  e.preventDefault();
  $("drop").classList.remove("over");
  if (e.dataTransfer.files.length === 1) upload(e.dataTransfer.files[0]);
  else error("请一次拖入一个 APK。");
};
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());
window.onhashchange = () => {
  error();
  refresh();
};
refresh();
setInterval(() => {
  if (!document.hidden) refresh();
}, 1300);
