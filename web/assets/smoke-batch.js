let batchTimer, batchVersion = 0;
const batchForm = $("batchForm");
let batchOptionsVersion = 0;

function loadBatchOptions(env, keep, form = batchForm) {
  const version = ++batchOptionsVersion;
  const current = () => version === batchOptionsVersion && String(env.id) === $("environmentId").value;
  const {live_store: live, recording_store: video, recording_id: recording, panel, tag} = form.elements;
  const saved = keep ? Object.fromEntries(new FormData(form)) : {};
  const reset = (field, label) => field.replaceChildren(new Option(label, ""));
  const add = (field, row) => {
    const option = new Option((row.name || "未命名") + " · " + row.id + (row.disabled ? "（停用）" : ""), row.id);
    option.disabled = !!row.disabled;
    field.add(option);
  };
  function choose(field, preferred) {
    const options = [...field.options].filter(o => o.value && !o.disabled);
    field.value = options.find(o => o.value === String(preferred))?.value ||
      (options.length === 1 ? options[0].value : "");
  }
  const query = "?environment_id=" + env.id;
  const stores = [live, video].filter(Boolean);
  stores.forEach(f => reset(f, "正在查询场地…"));
  if (stores.length) api("/api/scenarios/store-options" + query).then(rows => {
    if (!current()) return;
    for (const field of stores) {
      reset(field, rows.some(r => !r.disabled) ? "请选择场地" : "当前账号暂无可用场地");
      for (const row of rows) add(field, {...row, name:[row.shop, row.name].filter(Boolean).join(" / ")});
      choose(field, saved[field.name] || (field === live ? 116 : 301));
    }
  }).catch(() => {
    if (current()) stores.forEach(f => reset(f, "场地查询失败，请登录后刷新"));
  });
  let sequence = 0;
  async function loadPanels(restore) {
    const request = ++sequence;
    const id = recording.value;
    panel.required = tag.required = !!id;
    panel.disabled = tag.disabled = !id;
    panel.onchange = null;
    reset(panel, id ? "正在查询面板…" : "请先选择历史录像");
    reset(tag, "请先选择面板");
    if (!id) return;
    try {
      const [rows, account] = await Promise.all([
        api("/api/scenarios/recording-panels/" + encodeURIComponent(id) + query),
        api("/api/scenarios/account-panels" + query).catch(() => null)
      ]);
      if (!current() || request !== sequence) return;
      reset(panel, "请选择面板");
      const bound = rows.filter(row => row.tags.length);
      for (const row of rows) add(panel, {...row, name:"已绑定 · " + row.name + (row.tags.length ? "" : "（无标签）"), disabled:!row.tags.length});
      add(panel, {id:"0", name:"自动复用或添加默认面板"});
      for (const row of account || []) {
        if (!rows.some(p => p.account_id === row.id)) add(panel, {id:"new:"+row.id, name:"添加 · " + row.name});
      }
      if (!account) panel.add(new Option("账号面板查询失败，请刷新", ""));
      function showTags(preferred) {
        if (panel.value === "0" || panel.value.startsWith("new:")) {
          tag.replaceChildren(new Option("绑定后自动选择首个标签", "0"));
          return;
        }
        const tags = rows.find(r => String(r.id) === panel.value)?.tags || [];
        reset(tag, !panel.value ? "请先选择面板" : tags.length ? "请选择标签" : "此面板暂无标签");
        for (const row of tags) add(tag, row);
        choose(tag, preferred);
      }
      panel.onchange = () => showTags();
      choose(panel, restore && saved.panel || bound[0]?.id || "0");
      if (!panel.value) panel.value = String(bound[0]?.id || 0);
      showTags(restore && saved.panel === panel.value && saved.tag);
    } catch {
      if (current() && request === sequence) reset(panel, "面板查询失败，请刷新");
    }
  }
  reset(recording, "正在查询录像…");
  recording.onchange = () => loadPanels(false);
  loadPanels(false);
  api("/api/parameter-options/recordings" + query).then(rows => {
    if (!current()) return;
    reset(recording, recording.required ? "请选择录像" : "不选择，跳过集锦");
    for (const row of rows) add(recording, {id:row.value, name:row.label, disabled:row.disabled});
    if (saved.recording_id && rows.some(r => !r.disabled && String(r.value) === saved.recording_id)) {
      recording.value = saved.recording_id;
      loadPanels(true);
    }
  }).catch(() => {
    if (current()) reset(recording, "录像查询失败，请刷新");
  });
}

function pointValues(form) {
  const data = Object.fromEntries(new FormData(form));
  if (data.panel?.startsWith("new:")) {
    data.account_panel = data.panel.slice(4);
    data.panel = 0;
  }
  return data;
}

function openPanelPoint() {
  activatePage("panelPointCard", "panelPointNav");
  const env = environments.find(e => String(e.id) === $("environmentId").value);
  if (!env) return;
  const form = $("panelPointForm"), output = $("panelPointResult");
  const keep = form.dataset.env === String(env.id);
  if (!keep) form.reset();
  form.dataset.env = env.id;
  output.textContent = env.name + " · " + env.base_url;
  loadBatchOptions(env, keep, form);
  form.onsubmit = async event => {
    event.preventDefault();
    const data = pointValues(form);
    if (String(env.id) !== $("environmentId").value || !confirm(env.name + " · " + env.base_url +
        "\n确认在录像 " + data.recording_id + " 上执行 " + form.elements.panel.selectedOptions[0].text +
        " 并在第 " + data.second + " 秒打点？面板和打点将保留。")) return;
    const button = form.querySelector("button");
    button.disabled = true;
    output.textContent = "正在核对面板并打点…";
    try {
      const result = await api("/api/scenarios/panel-point/run", {method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({...data, environment_id:env.id, allow_write:true})});
      if (form.dataset.env === String(env.id)) showExecution(output, result, "录像添加面板并打点", result.message);
    } catch (err) { output.textContent = err.message; }
    finally { button.disabled = false; }
  };
}

function openSmokeBatch() {
  setWorkspace("smoke");
  activatePage("batchPage", "batchNav");
  $("workspaceTitle").textContent = "场景冒烟测试 / 一键冒烟测试";
  const env = environments.find(e => String(e.id) === $("environmentId").value);
  if (!env) return;
  const scope = JSON.stringify([env.id, env.kind, env.base_url]);
  const keep = batchForm.dataset.scope === scope;
  if (!keep) batchForm.reset();
  loadBatchOptions(env, keep);
  batchForm.dataset.scope = scope;
  $("batchWarning").hidden = env.kind !== "prod";
  $("batchEnv").textContent = (env.kind === "prod" ? "正式环境" : "测试环境") + " · " + env.name + " · " + env.base_url;
  $("batchResult").hidden = true;
  $("batchStart").disabled = true;
  $("batchStart").textContent = "正在读取状态…";
  clearTimeout(batchTimer);
  pollSmokeBatch(env, ++batchVersion);
}

async function pollSmokeBatch(env, version) {
  try {
    const job = await api("/api/smoke-batches/" + env.id);
    if (version !== batchVersion) return;
    const running = job.status === "running";
    $("batchStart").disabled = running || !["test", "prod"].includes(env.kind);
    $("batchStart").textContent = running ? "执行中…" :
      env.kind === "prod" ? "开始正式环境冒烟测试" : "开始一键冒烟测试";
    $("batchResult").hidden = job.status === "idle";
    if (job.status === "idle") return;
    const labels = {passed:"通过",failed:"失败",skipped:"跳过",error:"异常"};
    const counts = Object.entries(labels).map(([key,label]) =>
      label + " " + job.steps.filter(s => s.status === key).length).join(" · ");
    $("batchProgress").max = job.total;
    $("batchProgress").value = job.steps.length;
    const finished = job.status === "completed";
    $("batchStatus").textContent = job.error || ((running ? "正在执行：" + job.current :
      finished ? "一键冒烟测试已完成" : "一键冒烟测试已结束") +
      "　" + job.steps.length + "/" + job.total + "　" + counts);
    $("batchReport").hidden = !job.url;
    if (job.url) $("batchReport").href = job.url;
    $("batchSteps").innerHTML = job.steps.map((s,i) =>
      '<div><b class="' + esc(s.status) + '">' + labels[s.status] + '</b><span>' +
      (i+1) + '. ' + esc(s.name) + '</span><span class="muted">' + esc(s.reason) +
      '</span><small>' + s.duration_ms + ' ms</small></div>').join("");
    if (running) batchTimer = setTimeout(() => pollSmokeBatch(env, version), 1500);
  } catch (err) {
    if (version !== batchVersion) return;
    $("batchResult").hidden = false;
    $("batchStatus").textContent = "无法读取一键冒烟测试状态";
    $("batchSteps").innerHTML = '<div><b class="error">异常</b><span>' +
      esc(err.message) + '。请重启平台服务后重新打开此页面。</span></div>';
    $("batchReport").hidden = true;
    $("batchStart").disabled = true;
    $("batchStart").textContent = "状态未知，请重新打开";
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
  if (!env || $("batchStart").disabled) return;
  if (batchForm.dataset.scope !== JSON.stringify([env.id, env.kind, env.base_url])) {
    openSmokeBatch();
    return;
  }
  const data = pointValues(batchForm);
  const selected = key => batchForm.elements[key].selectedOptions[0].text;
  const clip = data.recording_id ? "录像 " + selected("recording_id") + " · " + selected("panel") + "，面板和打点会保留。" : "未指定历史录像，将跳过集锦。";
  const label = env.kind === "prod" ? "正式环境（可能产生真实扣费）" : "测试环境";
  if (!confirm(label + " · " + env.name + " · " + env.base_url +
      "\n直播场地 " + selected("live_store") + "，录像场地 " + selected("recording_store") +
      "。凭证留空时自动查询当前账号对应业务的可用凭证。\n将预约直播和录像，创建资源及账号，并尝试清理本轮数据。失败时可能需要手动清理。\n" +
      clip + "\n确认执行？")) return;
  const version = ++batchVersion;
  $("batchStart").disabled = true;
  $("batchStart").textContent = "正在提交…";
  $("batchResult").hidden = false;
  $("batchStatus").textContent = "已提交，正在启动一键冒烟测试…";
  $("batchProgress").removeAttribute("value");
  $("batchSteps").innerHTML = '<div><b>准备中</b><span>正在连接当前环境并创建执行任务，请稍候…</span></div>';
  $("batchReport").hidden = true;
  $("batchResult").scrollIntoView({block:"nearest"});
  try {
    await api("/api/smoke-batches", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({...data, environment_id:env.id, base_url:env.base_url, confirmed_kind:env.kind, allow_write:true})});
    if (version === batchVersion) {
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
