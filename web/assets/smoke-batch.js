let batchTimer, batchVersion = 0;
const batchForm = $("batchForm");

function openSmokeBatch() {
  setWorkspace("smoke");
  activatePage("batchPage", "batchNav");
  $("workspaceTitle").textContent = "场景冒烟测试 / 一键冒烟测试";
  const env = environments.find(e => String(e.id) === $("environmentId").value);
  if (!env) return;
  if (batchForm.dataset.env !== String(env.id)) batchForm.reset();
  batchForm.dataset.env = env.id;
  $("batchEnv").textContent = env.name + " · " + env.base_url + (env.kind === "test" ? "" : " · 仅限测试环境");
  $("batchResult").hidden = true;
  $("batchStart").disabled = true;
  clearTimeout(batchTimer);
  pollSmokeBatch(env, ++batchVersion);
}

async function pollSmokeBatch(env, version) {
  try {
    const job = await api("/api/smoke-batches/" + env.id);
    if (version !== batchVersion) return;
    const running = job.status === "running";
    $("batchStart").disabled = running || env.kind !== "test";
    $("batchStart").textContent = running ? "执行中…" : "开始一键冒烟测试";
    $("batchResult").hidden = job.status === "idle";
    if (job.status === "idle") return;
    const labels = {passed:"通过",failed:"失败",skipped:"跳过",error:"异常"};
    const counts = Object.entries(labels).map(([key,label]) =>
      label + " " + job.steps.filter(s => s.status === key).length).join(" · ");
    $("batchProgress").max = job.total;
    $("batchProgress").value = job.steps.length;
    $("batchStatus").textContent = job.error || ((running ? job.current : "执行结束") +
      "　" + job.steps.length + "/" + job.total + "　" + counts);
    $("batchReport").hidden = !job.url;
    if (job.url) $("batchReport").href = job.url;
    $("batchSteps").innerHTML = job.steps.map((s,i) =>
      '<div><b class="' + esc(s.status) + '">' + labels[s.status] + '</b><span>' +
      (i+1) + '. ' + esc(s.name) + '</span><span class="muted">' + esc(s.reason) +
      '</span><small>' + s.duration_ms + ' ms</small></div>').join("");
    if (running) batchTimer = setTimeout(() => pollSmokeBatch(env, version), 1500);
  } catch (err) {
    if (version === batchVersion) $("batchEnv").textContent = err.message + "，请重新打开一键冒烟测试查看进度";
  }
}

$("environmentId").addEventListener("change", () => {
  clearTimeout(batchTimer);
  batchVersion++;
  batchForm.reset();
  if ($("batchPage").classList.contains("active")) openSmokeBatch();
});
batchForm.onsubmit = async event => {
  event.preventDefault();
  const env = environments.find(e => String(e.id) === $("environmentId").value);
  if (!env || String(env.id) !== batchForm.dataset.env || $("batchStart").disabled) return;
  const data = Object.fromEntries(new FormData(batchForm));
  const clip = data.recording_id ? "将对录像 " + data.recording_id + " 打点。" : "未指定历史录像，将跳过集锦。";
  if (!confirm(env.name + " · " + env.base_url + "\n将使用凭证预约直播和录像，创建测试资源及账号，并尝试清理本轮数据。失败时可能需要手动清理。\n" + clip + "\n确认执行？")) return;
  const version = ++batchVersion;
  $("batchStart").disabled = true;
  try {
    await api("/api/smoke-batches", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({...data, environment_id:env.id, base_url:env.base_url, allow_write:true})});
    if (version === batchVersion) {
      $("batchResult").hidden = false;
      $("batchStatus").textContent = "已开始执行…";
      $("batchSteps").replaceChildren();
      $("batchReport").hidden = true;
      $("batchResult").scrollIntoView({block:"nearest"});
    }
  } catch (err) {
    if (version === batchVersion) alert(err.message);
  } finally {
    if (version === batchVersion) pollSmokeBatch(env, version);
  }
};
