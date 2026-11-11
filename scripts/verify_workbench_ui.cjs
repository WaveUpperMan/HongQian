// Exercise the two published workbench paths in an isolated local Chromium profile.
// Usage: node scripts/verify_workbench_ui.cjs URL POWER_APK SERVICE_APK OUTPUT PROFILE BROWSER
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { createHash } = require("node:crypto");
const [url, positive, negative, destination, profile, binary] = process.argv.slice(2);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const hash = (bytes) => createHash("sha256").update(bytes).digest("hex");
const verified = [];
const record = { started: new Date().toISOString(), url, verified, status: "running" };
let client,
  browser,
  serial = 0;
const pending = new Map();
function save() {
  fs.writeFileSync(path.join(destination, "verification.json"), JSON.stringify(record, null, 2) + "\n");
}
async function until(check, timeout = 120000) {
  const deadline = Date.now() + timeout;
  do {
    const result = await check();
    if (result) return result;
    await sleep(250);
  } while (Date.now() < deadline);
  throw new Error("Timed out waiting for " + String(check));
}
function send(method, params = {}) {
  const id = ++serial;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    client.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression) {
  const result = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails)
    throw new Error(result.exceptionDetails.exception?.description || "Page execution failed");
  return result.result.value;
}
async function screenshot(filename) {
  const png = Buffer.from((await send("Page.captureScreenshot")).data, "base64");
  fs.writeFileSync(path.join(destination, filename), png);
  verified.push({ screenshot: filename, sha256: hash(png) });
}
async function viewport(width, height) {
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
  assert.ok(
    await evaluate("document.documentElement.scrollWidth <= innerWidth"),
    "Page overflows horizontally",
  );
}
async function waitRun(apk, stage, status) {
  const run = await until(async () => {
    const id = await evaluate("location.hash.slice(1)");
    if (!/^[a-f0-9]{32}$/.test(id)) return;
    const value = await (await fetch(url + "api/runs/" + id)).json();
    if (value.name !== path.basename(apk) || value.busy) return;
    if (value.stages[stage] === status) return value;
    if (["failed", "interrupted", "blocked"].includes(value.stages[value.stage])) {
      throw new Error(
        JSON.stringify({ id, stage: value.stage, error: value.error, diagnostics: value.diagnostics }),
      );
    }
  }, 300000);
  assert.equal(run.sha256, hash(fs.readFileSync(apk)));
  verified.push({ id: run.id, apk: run.name, stage, status });
  save();
  return run;
}
async function action(label) {
  await until(() =>
    evaluate(
      "!document.getElementById('action').hidden && document.getElementById('action').innerText === " +
        JSON.stringify(label),
    ),
  );
  await evaluate("document.getElementById('action').click()");
}
async function main() {
  assert.equal(new URL(url).hostname, "127.0.0.1");
  assert.equal(
    hash(fs.readFileSync(positive)),
    "b3314fd00af283b7a136fe4f3331e0dc895c2f54ef2b1f9c4f74740fa66d302f",
  );
  fs.mkdirSync(destination);
  record.createdOutput = true;
  fs.mkdirSync(profile);
  save();
  browser = spawn(
    binary,
    [
      "--headless=new",
      "--no-first-run",
      "--disable-extensions",
      "--disable-background-networking",
      "--disable-gpu",
      "--remote-debugging-port=0",
      "--user-data-dir=" + path.resolve(profile),
      "about:blank",
    ],
    { windowsHide: true, stdio: "ignore" },
  );
  const endpoint = path.join(profile, "DevToolsActivePort");
  const port = await until(
    () => fs.existsSync(endpoint) && fs.readFileSync(endpoint, "utf8").split("\n")[0],
    30000,
  );
  const tabs = await (await fetch("http://127.0.0.1:" + port + "/json/list")).json();
  client = new WebSocket(tabs.find((tab) => tab.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    client.onopen = resolve;
    client.onerror = reject;
  });
  client.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (!pending.has(message.id)) return;
    const callback = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) callback.reject(new Error(message.error.message));
    else callback.resolve(message.result);
  };
  record.browser = await send("Browser.getVersion");
  await send("Page.enable");
  await send("Page.navigate", { url });
  await until(() => evaluate("document.readyState === 'complete' && !!document.getElementById('picker')"));
  await viewport(1360, 900);
  await screenshot("01-import.png");
  const { root } = await send("DOM.getDocument");
  const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: "#picker" });
  await send("DOM.setFileInputFiles", { nodeId, files: [path.resolve(positive)] });
  const first = await waitRun(positive, "convert", "passed");
  const project = await fetch(url + "api/runs/" + first.id + "/files/project");
  assert.equal(project.status, 200);
  assert.equal(hash(Buffer.from(await project.arrayBuffer())), first.project_sha256);
  await action("构建 HAP");
  const built = await waitRun(positive, "build", "passed");
  const hap = await fetch(url + "api/runs/" + first.id + "/files/hap");
  assert.equal(hap.status, 200);
  assert.equal(hash(Buffer.from(await hap.arrayBuffer())), built.hap_sha256);
  await action("在模拟器启动");
  const launched = await waitRun(positive, "launch", "passed");
  assert.equal(launched.stages.install, "passed");
  assert.equal(launched.behavior, "not_run");
  await until(() =>
    evaluate(
      "!document.getElementById('preview').hidden && document.getElementById('screen').naturalWidth > 0",
    ),
  );
  await screenshot("02-launched.png");
  await evaluate("document.getElementById('new').click()");
  await until(() => evaluate("!document.getElementById('import').hidden"));
  const encoded = fs.readFileSync(negative).toString("base64");
  await evaluate(
    "(function(){const transfer=new DataTransfer();transfer.items.add(new File([Uint8Array.from(atob(" +
      JSON.stringify(encoded) +
      "),c=>c.charCodeAt(0))]," +
      JSON.stringify(path.basename(negative)) +
      "));document.getElementById('drop').dispatchEvent(new DragEvent('drop',{dataTransfer:transfer,bubbles:true,cancelable:true}));})()",
  );
  const blocked = await waitRun(negative, "convert", "blocked");
  assert.deepEqual(blocked.actions, []);
  assert.ok(blocked.diagnostics.some((d) => /service/i.test(d.message)));
  assert.ok(!blocked.files.includes("hap"));
  await until(() =>
    evaluate(
      "document.getElementById('action').hidden && /service/i.test(document.getElementById('notice').innerText)",
    ),
  );
  const refusal = await fetch(url + "api/runs/" + blocked.id + "/build", {
    method: "POST",
    headers: { "X-HongQian-Action": "local" },
  });
  assert.equal(refusal.status, 409);
  await screenshot("03-blocked.png");
  await viewport(390, 844);
  await screenshot("04-mobile.png");
  await send("Page.reload");
  await until(() => evaluate("document.getElementById('name')?.innerText === " + JSON.stringify(blocked.name)));
  await evaluate(
    "Array.from(document.querySelectorAll('#history button')).find(b=>b.dataset.runId===" +
      JSON.stringify(first.id) +
      ").click()",
  );
  await until(() =>
    evaluate(
      "location.hash === " +
        JSON.stringify("#" + first.id) +
        " && document.getElementById('screen').naturalWidth > 0",
    ),
  );
  Object.assign(record, {
    status: "passed",
    positive: first.id,
    blocked: blocked.id,
    blocked_build_http: refusal.status,
    project_sha256: first.project_sha256,
    hap_sha256: built.hap_sha256,
    behavior: launched.behavior,
  });
}
main()
  .catch((error) => {
    record.status = "failed";
    record.error = String(error.stack);
    console.error(record.error);
    process.exitCode = 1;
  })
  .finally(async () => {
    record.finished = new Date().toISOString();
    if (record.createdOutput) save();
    if (client?.readyState === WebSocket.OPEN) {
      await Promise.race([send("Browser.close"), sleep(1000)]);
      client.close();
    }
    if (browser && browser.exitCode === null) browser.kill();
  });
