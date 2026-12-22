let deviceVenueTarget = null,
  deviceDeleteEnvironment = null;
async function showDeviceCreate() {
  activatePage("deviceCreateCard", "deviceCreateNav");
  $("deviceName").value = "自动设备" + scenarioSuffix();
  const suffix = crypto.getRandomValues(new Uint8Array(5));
  $("deviceSn").value = ["02", ...Array.from(suffix, (byte) => byte.toString(16).padStart(2, "0"))]
    .join(":")
    .toUpperCase();
  deviceVenueTarget = null;
  $("deviceCreateRun").disabled = true;
  const environmentId = Number($("environmentId").value),
    env = environments.find((e) => e.id === environmentId);
  try {
    const context = await api("/api/scenarios/create-device?environment_id=" + environmentId),
      target = context.target;
    if (!context.ready) throw new Error("请先在当前环境成功创建球馆和场地");
    deviceVenueTarget = { ...target, environment_id: environmentId };
    $("deviceVenueTarget").textContent =
      `环境：${env.name} · ${env.base_url}\n球馆：${target.shop_name}（${target.shop_id}）\n场地：${target.store_name}（${target.store_id}）`;
    $("deviceCreateRun").disabled = false;
  } catch (e) {
    $("deviceVenueTarget").textContent = e.message;
  }
}
async function createLinkedDevice() {
  const target = deviceVenueTarget;
  if (!target || $("deviceCreateRun").disabled) return;
  const body = {
    environment_id: target.environment_id,
    venue_version: target.version,
    device_name: $("deviceName").value.trim(),
    device_sn: $("deviceSn").value.trim(),
    is_aliyun: $("deviceAliyun").value === "true",
    allow_write: true,
  };
  if (!body.device_name || !body.device_sn) {
    alert("请填写设备名称和编号");
    return;
  }
  if (!confirm(`确认在 ${target.base_url} 创建设备并关联到场地 ${target.store_name}（${target.store_id}）？`))
    return;
  $("deviceCreateRun").disabled = true;
  try {
    const result = await api("/api/scenarios/create-device/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    showExecution($("deviceCreateResult"), result, "创建设备并关联场地", `设备 ID：${result.device_id ?? "—"} · 场地 ID：${result.store_id}`);
  } catch (e) {
    $("deviceCreateResult").textContent = e.message;
  } finally {
    $("deviceCreateRun").disabled = false;
  }
}
async function showDeviceDelete() {
  activatePage("deviceDeleteCard", "deviceDeleteNav");
  $("deviceDeleteRun").disabled = true;
  $("deviceDeleteRecords").replaceChildren();
  deviceDeleteEnvironment = Number($("environmentId").value);
  try {
    const reports = await api("/api/scenarios/delete-device?environment_id=" + deviceDeleteEnvironment);
    const env = environments.find((e) => e.id === deviceDeleteEnvironment);
    const ready = reports.filter((r) => r.can_delete);
    $("deviceDeleteRecords").replaceChildren(
      ...ready.map(
        (r) =>
          new Option(
            `${r.device_name} · 设备 ${r.device_id} · 球馆 ${r.shop_id} / 场地 ${r.store_id}`,
            r.run_id,
          ),
      ),
    );
    $("deviceDeleteRun").disabled = !ready.length;
    $("deviceDeleteResult").innerHTML = (ready.length ? "请选择本次创建的设备。" : "没有待删除的本次设备记录") + scenarioDetails("设备记录", reports);
  } catch (e) {
    $("deviceDeleteResult").textContent = e.message;
  }
}
async function deleteCreatedDevice() {
  if ($("deviceDeleteRun").disabled) return;
  const choice = $("deviceDeleteRecords").selectedOptions[0];
  if (!choice || !confirm("确认删除 " + choice.text + "？")) return;
  $("deviceDeleteRun").disabled = true;
  try {
    const result = await api("/api/scenarios/delete-device/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        environment_id: deviceDeleteEnvironment,
        run_id: choice.value,
        allow_write: true,
      }),
    });
    showExecution($("deviceDeleteResult"), result, "删除设备", `设备 ID：${result.device_id}`);
  } catch (e) {
    $("deviceDeleteResult").textContent = e.message;
  }
}
let deleteVenueTarget = null;
async function showDeleteVenue() {
  activatePage("deleteVenueCard", "deleteVenueNav");
  deleteVenueTarget = null;
  $("deleteVenueRun").disabled = true;
  $("deleteVenueResult").textContent = "";
  $("deleteVenueTarget").textContent = "读取关联数据…";
  const environmentId = Number($("environmentId").value);
  try {
    const target = await api("/api/scenarios/delete-venue?environment_id=" + environmentId);
    const env = environments.find((e) => e.id === environmentId);
    deleteVenueTarget = { ...target, environment_id: environmentId };
    const notes = {
      empty: "请先运行添加球馆和场地场景。",
      incomplete: "添加场景未完整成功，无法自动删除，请核查创建结果。",
      deleted: "场地和球馆已经删除。",
      running: "删除正在执行。",
      check_required: "上次执行未全部确认成功，请核查结果后处理。",
    };
    const ready = target.status === "ready" && target.base_url === env?.base_url;
    $("deleteVenueTarget").textContent =
      `环境：${env?.name || environmentId}\n地址：${env?.base_url || ""}\n球馆：${target.shop_name || "—"}（ID ${target.shop_id || "—"}）\n场地：${target.store_name || "—"}（ID ${target.store_id || "—"}）\n${ready ? "无需手动填写ID，点击按钮按顺序执行删除。" : notes[target.status] || "环境地址已变化，请重新添加。"}`;
    $("deleteVenueRun").disabled = !ready;
  } catch (e) {
    $("deleteVenueTarget").textContent = e.message;
  }
}
async function runDeleteVenue() {
  const target = deleteVenueTarget;
  if (!target || $("deleteVenueRun").disabled) return;
  $("deleteVenueRun").disabled = true;
  $("deleteVenueResult").textContent = "正在删除场地，成功后将删除球馆…";
  try {
    const result = await api("/api/scenarios/delete-venue/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ environment_id: target.environment_id, version: target.version }),
    });
    showExecution($("deleteVenueResult"), result, "删除场地和球馆");
  } catch (e) {
    $("deleteVenueResult").textContent = e.message;
  }
}
let venueEnvironmentId = null;
function showVenueScenario() {
  activatePage("venueCard", "venueNav");
  venueEnvironmentId = Number($("environmentId").value);
  const env = environments.find((e) => e.id === venueEnvironmentId);
  $("venueEnvironment").textContent = `当前环境：${env?.name || "未选择"} · ${env?.base_url || "地址未配置"}`;
  const fields = $("venueForm").elements;
  const suffix = scenarioSuffix();
  for (const [field, prefix] of [[fields.name, "自动球馆"], [fields.stores_name, "自动场地"]]) {
    if (!field.value || field.value === field.defaultValue) {
      field.defaultValue = prefix + suffix;
      field.value = field.defaultValue;
    }
  }
  fields.confirm_write.checked = false;
}
async function runVenueScenario(event) {
  event.preventDefault();
  const form = $("venueForm");
  if (!form.reportValidity() || $("venueRun").disabled) return;
  const values = Object.fromEntries(new FormData(form));
  const cities = values.city_ids.trim() ? values.city_ids.split(/[,，]/).map((s) => s.trim()) : [];
  if (cities.some((s) => !/^\d+$/.test(s))) {
    alert("城市ID请填写数字并用逗号分隔");
    return;
  }
  $("venueRun").disabled = true;
  $("venueResult").textContent = "正在创建球馆，成功后自动创建子场地…";
  try {
    const result = await api("/api/scenarios/create-venue/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        environment_id: venueEnvironmentId,
        allow_write: true,
        name: values.name,
        stores_name: values.stores_name,
        status: Number(values.status),
        stores_status: Number(values.stores_status),
        stores_type: values.stores_type,
        field_type: values.field_type,
        address: values.address,
        phone: values.phone,
        city_id: cities.map(Number),
      }),
    });
    showExecution($("venueResult"), result, "添加球馆和场地", `球馆 ID：${result.shop_id ?? "—"} · 场地 ID：${result.store_id ?? "—"}`);
  } catch (e) {
    $("venueResult").textContent = "请求未完成，请先核查是否已创建球馆，再决定是否重试。" + e.message;
  } finally {
    $("venueRun").disabled = false;
    form.elements.confirm_write.checked = false;
  }
}
let deleteLiveTarget = null;
async function showDeleteLive() {
  activatePage("deleteLiveDialog", "deleteLiveNav");
  $("deleteLiveRun").disabled = true;
  $("deleteLiveResult").textContent = "";
  $("deleteLiveTarget").textContent = "正在读取关联直播…";
  try {
    const environmentId = Number($("environmentId").value);
    const target = await api("/api/scenarios/delete-live?environment_id=" + environmentId);
    const env = environments.find((e) => e.id === environmentId);
    deleteLiveTarget = { ...target, environment_id: environmentId };
    const messages = {
      empty: "请先运行创建直播场景。",
      missing_id: "创建响应缺少预约ID或球局ID，无法自动删除。",
      deleted: "这场直播已处理完成。",
      running: "正在处理，请勿重复执行。",
      check_required: "上次执行未全部成功，请核查各步骤结果后处理。",
    };
    $("deleteLiveTarget").textContent =
      `环境：${env?.name || environmentId}\n直播名称：${target.name || "—"}\n预约ID：${target.reservation_id || "—"}\n球局ID：${target.match_id || "—"}\n${target.status === "ready" ? "1. POST /develop/matches-end/" + target.match_id + "\n2. GET /develop/matches 核对关联\n3. DELETE /develop/reservations\n4–5. GET /develop/reservations 两次复查" : messages[target.status] || target.status}`;
    $("deleteLiveRun").disabled = target.status !== "ready";
  } catch (e) {
    $("deleteLiveTarget").textContent = e.message;
  }
}
async function runDeleteLive() {
  const target = deleteLiveTarget;
  if (!target) return;
  if (
    !confirm(`确认结束直播“${target.name}”（球局 ${target.match_id}），核对关联后删除预约 ${target.reservation_id}？`)
  )
    return;
  $("deleteLiveRun").disabled = true;
  $("deleteLiveResult").textContent = "正在按顺序执行…";
  try {
    const result = await api("/api/scenarios/delete-live/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        environment_id: target.environment_id,
        version: target.version,
        allow_write: true,
      }),
    });
    showExecution($("deleteLiveResult"), result, "结束直播并删除预约");
  } catch (e) {
    $("deleteLiveResult").textContent = e.message;
  }
}
let cancelRecordingTarget = null;
async function showCancelRecording(expectedId = null) {
  cancelRecordingTarget = null;
  activatePage("cancelRecordingDialog", "cancelRecordingNav");
  $("cancelRecordingRun").disabled = true;
  $("cancelRecordingResult").textContent = "";
  $("cancelRecordingTarget").textContent = "正在读取关联录像…";
  try {
    const environmentId = Number($("environmentId").value);
    const target = await api("/api/scenarios/cancel-recording?environment_id=" + environmentId);
    const env = environments.find((e) => e.id === environmentId);
    if (environmentId !== Number($("environmentId").value)) return;
    if (expectedId && target.recording_id !== expectedId) {
      $("cancelRecordingTarget").textContent = "最新录像已变化，请从侧栏重新核对取消目标。";
      return;
    }
    cancelRecordingTarget = { ...target, environment_id: environmentId };
    const messages = {
      empty: "当前环境没有关联录像，请先运行创建录像场景。",
      missing_id: "未能唯一关联录像 ID，无法自动取消。请先核查录像列表。",
      cancelled: "这条录像已取消。",
      running: "正在取消，请勿重复操作。",
      check_required: "上次取消未确认成功，请先核查业务状态。",
    };
    $("cancelRecordingTarget").textContent =
      `环境：${env?.name || environmentId}\n录像名称：${target.name || "—"}\n录像ID：${target.recording_id || "—"}\n${target.status === "ready" ? "POST /develop/recordings/cancel/" + target.recording_id : messages[target.status] || target.status}`;
    $("cancelRecordingRun").disabled = target.status !== "ready";
  } catch (e) {
    $("cancelRecordingTarget").textContent = e.message;
  }
}
async function runCancelRecording() {
  const target = cancelRecordingTarget;
  if (!target || target.status !== "ready" || target.environment_id !== Number($("environmentId").value)) return;
  const reason = $("cancelRecordingReason").value.trim();
  if (!reason) return alert("请填写取消原因");
  if (!confirm(`确认取消录像“${target.name}”（ID ${target.recording_id}）？可能触发退款申请。`)) return;
  $("cancelRecordingRun").disabled = true;
  try {
    const result = await api("/api/scenarios/cancel-recording/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        request_reason: reason,
        environment_id: target.environment_id,
        version: target.version,
        allow_write: true,
      }),
    });
    if (target !== cancelRecordingTarget) return;
    showExecution($("cancelRecordingResult"), result, "取消录像", [result.path, result.refund_message].filter(Boolean).join(" · "));
  } catch (e) {
    $("cancelRecordingResult").textContent = e.message;
  }
}
const $ = (id) => document.getElementById(id);
let environments = [],
  allCases = [],
  allRuns = [],
  currentGroup = "reservation",
  currentCategory = "直播预约",
  scenarioDefinition = null,
  scenarioSessionId = "",
  scenarioOpenDefaults = null,
  recordingScenarioDefinition = null,
  recordingScenarioOpenDefaults = null;
let currentWorkspace = "api",
  editingCaseId = null,
  lastEnvironmentId = null;
const businessScenarios = [
  {card:"panelPointCard", nav:"panelPointNav", title:"录像添加面板并打点",
   flow:"查询账号面板 → 添加或复用录像面板 → 打点并复查", open:() => openPanelPoint()},
  {
    card: "scenarioCard",
    nav: "scenarioNav",
    title: "创建直播",
    flow: "登录鉴权 → 创建预约订单 → 核对预约详情 → 关联授权码创建直播 → 查询直播列表",
    open: showScenarioPage,
  },
  {
    card: "recordingScenarioCard",
    nav: "recordingScenarioNav",
    title: "创建录像",
    flow: "查询设备 → 预览价格 → 创建录像 → 查询月计划 → 查询录像列表",
    open: showRecordingScenarioPage,
  },
  {
    card: "highlightCard",
    nav: "highlightNav",
    title: "打点创建集锦",
    flow: "核对面板 → 录像打点 → 复查打点 → 下发集锦剪辑任务",
    open: showHighlight,
  },
  {
    card: "viewHighlightCard", nav: "viewHighlightNav", title: "查看打点集锦",
    flow: "集锦列表 → 集锦详情 → 核对视频和打点", open: showViewHighlight,
  },
  {
    card: "venueCard",
    nav: "venueNav",
    title: "添加球馆和场地",
    flow: "登录鉴权 → 创建球馆 → 使用球馆 ID 创建场地",
    open: showVenueScenario,
  },
  {
    card: "deviceCreateCard",
    nav: "deviceCreateNav",
    title: "创建设备并关联场地",
    flow: "读取本次创建的球馆和场地 → 登录鉴权 → 创建设备并关联场地",
    open: showDeviceCreate,
  },
  {
    card: "cancelRecordingDialog",
    nav: "cancelRecordingNav",
    title: "取消录像",
    flow: "关联最近创建的录像 → 填写取消原因 → 取消录像 → 复查录像列表",
    open: showCancelRecording,
  },
  {
    card: "deleteLiveDialog",
    nav: "deleteLiveNav",
    title: "删除预约与直播",
    flow: "读取最近创建的直播 → 结束直播 → 核对直播列表 → 删除预约 → 两次复查预约列表",
    open: showDeleteLive,
  },
  {
    card: "deleteVenueCard",
    nav: "deleteVenueNav",
    title: "删除场地和球馆",
    flow: "读取本次关联数据 → 删除场地 → 删除球馆",
    open: showDeleteVenue,
  },
  {
    card: "deviceDeleteCard",
    nav: "deviceDeleteNav",
    title: "删除本次设备",
    flow: "选择本次创建设备记录 → 登录鉴权 → 删除对应设备",
    open: showDeviceDelete,
  },
  ...ordinaryScenarios(),
];
const scenarioOrder = [
  "page-queryNav", "scenarioNav", "deleteLiveNav", "recordingScenarioNav", "cancelRecordingNav",
  "panelPointNav", "highlightNav", "viewHighlightNav", "delete-highlightNav",
  "venueNav", "deleteVenueNav",
  "deviceCreateNav", "deviceDeleteNav", "create-serverNav", "delete-serverNav",
  "create-groupNav", "delete-groupNav", "create-panelNav", "delete-panelNav",
  "create-roleNav", "delete-roleNav", "create-userNav", "delete-userNav"
];
businessScenarios.sort((a, b) => scenarioOrder.indexOf(a.nav) - scenarioOrder.indexOf(b.nav));
const scenarioMenu = $("scenarioNav").parentElement;
for (const item of businessScenarios) scenarioMenu.append($(item.nav));

function setWorkspace(workspace) {
  currentWorkspace = workspace;
  document
    .querySelectorAll(".api-nav")
    .forEach((el) => el.classList.toggle("workspace-hidden", workspace !== "api"));
  document
    .querySelectorAll(".smoke-nav")
    .forEach((el) => el.classList.toggle("workspace-hidden", workspace !== "smoke"));
  for (const [id, active] of [
    ["apiWorkspaceTab", workspace === "api"],
    ["smokeWorkspaceTab", workspace === "smoke"],
  ]) {
    $(id).classList.toggle("active", active);
    $(id).setAttribute("aria-pressed", String(active));
  }
  $("workspaceTitle").textContent = workspace === "api" ? "接口测试" : "场景冒烟测试";
  $("workspaceDescription").textContent =
    workspace === "api"
      ? "按接口维护请求、参数与断言，独立执行并查看接口测试报告。"
      : "选择业务流程，自动传递上下游参数，按步骤检查整条流程的执行结果。";
}
function showHistory() {
  setWorkspace("api");
  activatePage("historyCard", null);
  $("workspaceTitle").textContent = "运行记录";
  $("workspaceDescription").textContent = "按时间倒序查看当前环境的接口执行结果。";
}
function openApiWorkspace() {
  setWorkspace("api");
  activatePage(null, null);
  document.querySelector('.category-nav[data-group="' + currentGroup + '"]').classList.add("active");
  renderCases();
}
function showSmokeHome() {
  setWorkspace("smoke");
  activatePage("smokeHome", "smokeHomeNav");
}
function openBusinessScenario(index) {
  Promise.resolve(businessScenarios[index].open()).catch((e) => alert(e.message));
}
$("scenarioCatalog").innerHTML = businessScenarios
  .map(
    (scenario, index) =>
      `<article class="scenario-tile"><h3>${scenario.title}</h3><p>${scenario.flow}</p><button onclick="openBusinessScenario(${index})">进入场景</button></article>`,
  )
  .join("");
function activatePage(cardId, navId) {
  const scenario = businessScenarios.find((item) => item.card === cardId);
  if (scenario) {
    setWorkspace("smoke");
    $("workspaceTitle").textContent = "场景冒烟测试 / " + scenario.title;
  }
  if (cardId === "createCard") setWorkspace("api");
  document
    .querySelectorAll(".account-only,.create-only,.scenario-only,.smoke-home")
    .forEach((el) => el.classList.toggle("active", el.id === cardId));
  document.querySelectorAll(".api-only").forEach((el) => el.classList.toggle("hidden", cardId !== null));
  for (const [id,active] of [["historyTab",cardId==="historyCard"],["apiWorkspaceTab",currentWorkspace==="api" && !["historyCard","accountCard"].includes(cardId)],["smokeWorkspaceTab",currentWorkspace==="smoke" && cardId!=="accountCard"]]) {
    $(id).classList.toggle("active",active);
    $(id).setAttribute("aria-pressed",String(active));
  }
  $("smokeBack").classList.toggle("workspace-hidden", !scenario);
  document.querySelectorAll(".nav").forEach((el) => el.classList.toggle("active", el.id === navId));
  document.querySelectorAll(".modal.open").forEach((el) => el.classList.remove("open"));
  window.scrollTo(0, 0);
}
document.querySelector("main .grid").append($("cancelRecordingDialog"), $("deleteLiveDialog"));
document.querySelector("main .grid").append($("venueCard"));
document.querySelector("main .grid").append($("deleteVenueCard"));
document.querySelector("main .grid").append($("deviceCreateCard"), $("deviceDeleteCard"));
const groupCategory = Object.fromEntries(
  Array.from(document.querySelectorAll(".category-nav"), (el) => [el.dataset.group, el.dataset.category]),
);
function parseJson(id) {
  try {
    return JSON.parse($(id).value || "{}");
  } catch {
    alert(id + " 不是合法 JSON");
    throw new Error("JSON 格式错误");
  }
}
async function api(url, options) {
  const r = await fetch(url, options);
  const d = await r.json();
  if (!r.ok) throw new Error(d.detail || "请求失败");
  return d;
}
function esc(v) {
  return String(v ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
}
async function startPytestReport() {
  const env = environments.find((e) => String(e.id) === $("environmentId").value);
  if (!env) return;
  if (!$("reportScope").value) return alert("当前目录没有可批量执行的核心用例，请重新选择运行范围");
  const allowWrite = $("reportAllowWrite").checked;
  if (allowWrite && !confirm("确认在“" + env.name + "”执行写入类用例？这些接口会创建、修改或删除业务数据。"))
    return;
  $("reportStart").disabled = true;
  try {
    const report = await api("/api/reports", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        environment_id: env.id,
        category: $("reportScope").value === "current" ? currentCategory : null,
        allow_write: allowWrite,
      }),
    });
    $("reportMessage").innerHTML =
      '报告已创建，运行中可查看进度。<a target="_blank" rel="noopener" href="' +
      esc(report.url) +
      '">打开本次报告</a>';
    await loadReports();
  } catch (e) {
    $("reportMessage").textContent = e.message;
  } finally {
    $("reportStart").disabled = false;
  }
}
async function loadReports() {
  try {
    const reports = await api("/api/reports");
    const labels = { running: "运行中", completed: "已完成", error: "执行异常" };
    $("reportList").className = "report-links";
    $("reportList").innerHTML = reports.length
      ? "<table><tr><th>时间 / 环境</th><th>范围</th><th>状态</th><th>结果</th><th>接口报告</th></tr>" +
        reports
          .map(
            (r) =>
              `<tr><td>${esc(new Date(r.created_at * 1000).toLocaleString())} / ${esc(r.environment_name)}</td><td>${esc(r.category || "全部接口目录")}</td><td>${esc(labels[r.status])} ${r.completed}/${r.total}</td><td>通过 ${r.passed_count} · 失败 ${r.failed_count} · 跳过 ${r.skipped_count} · 错误 ${r.error_count}</td><td><a target="_blank" rel="noopener" href="${esc(r.url)}">查看报告</a> · <a href="/api/reports/${esc(r.id)}/download?format=html">下载 HTML</a> · <a href="/api/reports/${esc(r.id)}/download?format=zip">下载 ZIP</a></td></tr>`,
          )
          .join("") +
        "</table>"
      : "<p>运行接口测试后，可从这里打开历史接口报告。</p>";
  } catch (e) {
    $("reportList").textContent = e.message;
  }
}
setInterval(loadReports, 5000);
loadReports();
function hideStandalonePages() {
  $("accountCard").classList.remove("active");
  $("createCard").classList.remove("active");
  $("scenarioCard").classList.remove("active");
  $("recordingScenarioCard").classList.remove("active");
  $("accountNav").classList.remove("active");
  $("createNav").classList.remove("active");
  $("scenarioNav").classList.remove("active");
  $("recordingScenarioNav").classList.remove("active");
}
function showApiPage() {
  setWorkspace("api");
  activatePage(null, null);
}
function showAccountPage() {
  activatePage("accountCard", "accountNav");
  pollLoginStatus();
  $("workspaceTitle").textContent = "环境与账号";
  $("workspaceDescription").textContent = "配置两个测试工作区共用的执行环境与登录鉴权。";
}
function prepareEditor(item) {
  const select = $("caseCategory");
  select.querySelector("[data-doc-option]")?.remove();
  select.disabled = item?.module === docModule;
  if (select.disabled) {
    const option = new Option(item.category, item.category);
    option.dataset.docOption = "true";
    select.append(option);
  }
}
function showCreatePage() {
  prepareEditor();
  editingCaseId = null;
  activatePage("createCard", "createNav");
  $("caseEditorTitle").textContent = "新增接口用例";
  $("caseSave").textContent = "保存到所选目录";
  $("caseCategory").value = currentGroup === "all" ? "直播预约" : currentCategory;
  $("caseName").value = "";
  $("method").value = "GET";
  $("path").value = "";
  $("caseHeaders").value = "{}";
  $("params").value = "{}";
  $("body").value = "";
  $("assertions").value = '[{"type":"json_code","expected":200}]';
}
function editCase(id) {
  const item = allCases.find((c) => c.id === id);
  if (!item) return;
  prepareEditor(item);
  editingCaseId = id;
  activatePage("createCard", "createNav");
  $("caseEditorTitle").textContent = "编辑接口用例";
  $("caseSave").textContent = "保存修改";
  $("caseCategory").value = item.category;
  $("caseName").value = item.name;
  $("method").value = item.method;
  $("path").value = item.path;
  $("caseHeaders").value = JSON.stringify(item.headers || {}, null, 2);
  $("params").value = JSON.stringify(item.params || {}, null, 2);
  $("body").value = item.body;
  $("assertions").value = JSON.stringify(item.assertions || [], null, 2);
}
function scenarioTimes(start, durationMinutes) {
  const end = new Date(start.getTime() + durationMinutes * 60 * 1000);
  const format = (d) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
  return { start_time: format(start), end_time: format(end) };
}
function storeField(attribute) {
  return `<label>场地 *<select required disabled data-${attribute}="store_id"><option value="">正在查询当前账号的场地…</option></select></label>`;
}
async function refreshScenario(button) {
  const card = button.closest("section");
  const recording = card.id === "recordingScenarioCard";
  const fields = $(recording ? "recordingScenarioFields" : "scenarioFields");
  const submit = card.querySelector("button.scenario-run");
  if (button.disabled || submit.disabled) return;
  if (!recording && scenarioSessionId) return alert("直播已预约，请先完成当前场景。");
  const version = environmentVersion;
  const store = fields.querySelector("select");
  button.disabled = submit.disabled = true;
  button.textContent = "刷新中…";
  try {
    const definition = await api("/api/scenarios/create-" + (recording ? "recording" : "live"));
    if (version !== environmentVersion || store !== fields.querySelector("select") || (!recording && scenarioSessionId)) return;
    const edited = new Map();
    const key = recording ? "recordingScenarioVariable" : "scenarioVariable";
    for (const input of fields.querySelectorAll("input")) {
      if (!input.readOnly && input.value !== input.defaultValue) edited.set(input.dataset[key], input.value);
    }
    const defaults = recording ? recordingScenarioOpenDefaults : scenarioOpenDefaults;
    if (!edited.has("start_time") && !edited.has("end_time")) {
      Object.assign(defaults, scenarioTimes(new Date(Math.floor(Date.now() / 60000) * 60000), 20));
    }
    if (recording) recordingScenarioDefinition = definition;
    else scenarioDefinition = definition;
    const loading = recording ? renderRecordingScenario(undefined, store?.value) : renderScenario(undefined, store?.value);
    for (const input of fields.querySelectorAll("input")) {
      if (!input.readOnly && edited.has(input.dataset[key])) input.value = edited.get(input.dataset[key]);
    }
    await loading;
  } catch (error) {
    if (version === environmentVersion) alert("刷新失败：" + error.message);
  } finally {
    button.disabled = submit.disabled = false;
    button.textContent = "刷新全部";
  }
}
const storeLoads = new WeakMap();
async function loadStores(select, previous) {
  if (!select) return;
  const envId = $("environmentId").value;
  const request = {};
  storeLoads.set(select, request);
  const current = () => select.isConnected && storeLoads.get(select) === request && envId === $("environmentId").value;
  const recording = select.hasAttribute("data-recording-scenario-variable");
  const confirm = $(recording ? "recordingScenarioWriteConfirm" : "scenarioWriteConfirm");
  confirm.checked = false;
  select.onchange = () => { confirm.checked = false; };
  select.disabled = true;
  select.replaceChildren(new Option("正在查询当前账号的场地…", ""));
  try {
    const rows = await api("/api/scenarios/store-options?environment_id=" + encodeURIComponent(envId));
    if (!current()) return;
    const available = rows.filter(row => !row.disabled);
    select.replaceChildren(new Option(available.length ? "请选择场地" : "当前账号暂无可用场地", ""));
    for (const row of rows) {
      const option = new Option([row.shop, row.name].filter(Boolean).join(" / ") + (row.disabled ? "（停用）" : ""), row.id);
      option.disabled = row.disabled;
      select.add(option);
    }
    const preferred = recording ? 301 : 116;
    const choice = previous ? available.find(row => String(row.id) === previous) :
      available.find(row => row.id === preferred) || (available.length === 1 && available[0]);
    if (choice) select.value = String(choice.id);
    select.disabled = !available.length;
    select.dataset.environment = envId;
  } catch (error) {
    if (current()) select.replaceChildren(new Option("加载失败，请登录后点击刷新全部：" + error.message, ""));
  }
}
function selectedStore(container) {
  const field = $(container).querySelector("select");
  if (field && !field.disabled && field.value && field.dataset.environment === $("environmentId").value) return true;
  alert("请先选择当前环境的可用场地");
  return false;
}
async function showScenarioPage() {
  activatePage("scenarioCard", "scenarioNav");
  if (!scenarioSessionId)
    scenarioOpenDefaults = {
      voucher_code: "",
      matches_name: "自动直播" + scenarioSuffix(),
      ...scenarioTimes(new Date(Math.floor(Date.now() / 60000) * 60000), 20),
    };
  if (!scenarioDefinition) scenarioDefinition = await api("/api/scenarios/create-live");
  renderScenario();
}
function renderScenario(fields = scenarioDefinition?.fields || [], previous) {
  $("scenarioFlow").innerHTML = (scenarioDefinition?.steps || [])
    .map(
      (s, i) =>
        `<div class="scenario-step"><b>${i + 1}. ${esc(s.name)}</b><span>${esc(s.method)} ${esc(s.path)}</span>${s.association ? `<small>${esc(s.association)}</small>` : ""}</div>`,
    )
    .join("");
  const env = environments.find((x) => String(x.id) === $("environmentId").value);
  const values = { ...(env?.variables || {}), ...scenarioOpenDefaults };
  $("scenarioFields").innerHTML = fields
    .map(
      (f) => f.name === "store_id" ? storeField("scenario-variable") :
        `<label>${esc(f.label)}${f.required ? " *" : ""}<input data-scenario-variable="${esc(f.name)}" value="${esc(values[f.name] ?? f.default ?? "")}" placeholder="${esc(f.hint)}" ${f.readonly ? "readonly" : ""}></label>`,
    )
    .join("");
  return loadStores($("scenarioFields").querySelector("select"), previous);
}
async function showRecordingScenarioPage() {
  activatePage("recordingScenarioCard", "recordingScenarioNav");
  $("recordingScenarioResult").textContent = "";
  $("recordingScenarioWriteConfirm").checked = false;
  recordingScenarioOpenDefaults = {
    recording_name: "自动录像" + scenarioSuffix(),
    voucher_code: "",
    ...scenarioTimes(new Date(Math.floor(Date.now() / 60000) * 60000), 20),
  };
  if (!recordingScenarioDefinition)
    recordingScenarioDefinition = await api("/api/scenarios/create-recording");
  renderRecordingScenario();
}
function renderRecordingScenario(fields = recordingScenarioDefinition?.fields || [], previous) {
  $("recordingScenarioFlow").innerHTML = (recordingScenarioDefinition?.steps || [])
    .map(
      (s, i) =>
        `<div class="scenario-step"><b>${i + 1}. ${esc(s.name)}</b><span>${esc(s.method)} ${esc(s.path)}</span></div>`,
    )
    .join("");
  const env = environments.find((x) => String(x.id) === $("environmentId").value);
  const values = { ...(env?.variables || {}), ...recordingScenarioOpenDefaults };
  $("recordingScenarioFields").innerHTML = fields
    .map(
      (f) => f.name === "store_id" ? storeField("recording-scenario-variable") :
        `<label>${esc(f.label)}${f.required ? " *" : ""}<input data-recording-scenario-variable="${esc(f.name)}" value="${esc(values[f.name] ?? f.default ?? "")}" placeholder="${esc(f.hint)}"></label>`,
    )
    .join("");
  return loadStores($("recordingScenarioFields").querySelector("select"), previous);
}
function recordingScenarioVariables() {
  const variables = {};
  document.querySelectorAll("[data-recording-scenario-variable]").forEach((input) => {
    if (input.value.trim()) variables[input.dataset.recordingScenarioVariable] =
      input.dataset.recordingScenarioVariable === "store_id" ? Number(input.value) : input.value.trim();
  });
  return variables;
}
function scenarioBadge(status) {
  const passed = ["passed", "ready", "deleted"].includes(status);
  const pending = ["needs_input", "skipped"].includes(status);
  const tone = passed ? "success" : pending ? "pending" : "failure";
  const text = passed ? "通过" : pending ? (status === "skipped" ? "已跳过" : "待补充") : "未通过";
  return `<span class="step-badge ${tone}">${text}</span>`;
}

function scenarioDetails(label, value) {
  if (value == null || value === "") return "";
  let content = value;
  if (typeof value === "string") {
    try {
      content = JSON.parse(value);
    } catch {
      // 长响应可能被截断，仍将中文转义序列还原为可读文本。
      content = value.replace(/\\u([4-9a-f][0-9a-f]{3})/gi, (match, hex) => {
        const code = parseInt(hex, 16);
        return code >= 0x4e00 && code <= 0x9fff ? String.fromCharCode(code) : match;
      });
    }
  }
  const text = typeof content === "string" ? content : JSON.stringify(content, null, 2);
  return `<details><summary>${label}</summary><pre>${esc(text)}</pre></details>`;
}

function scenarioStep(step, index) {
  const meta = [
    step.http_status ? "HTTP " + step.http_status : "无 HTTP 响应",
    step.business_code != null && "业务码 " + step.business_code,
    step.duration_ms != null && step.duration_ms + " ms",
  ].filter(Boolean);
  const route = [step.method, step.path, step.ids && "ids=" + JSON.stringify(step.ids)].filter(Boolean).join(" ");
  return `<li class="execution-step">
    <div class="execution-line"><b>${index + 1}. ${esc(step.name || "执行步骤")}</b>
      ${scenarioBadge(step.status)}<span class="execution-meta">${esc(meta.join(" · "))}</span></div>
    ${route ? `<div class="execution-meta">${esc(route)}</div>` : ""}
    ${step.association ? `<div>关联：${esc(step.association)}</div>` : ""}
    ${step.error ? `<div class="bad">${esc(step.error)}</div>` : ""}
    ${scenarioDetails("请求参数", step.form ?? step.body)}
    ${scenarioDetails("响应详情", step.response)}
  </li>`;
}

function showExecution(output, result, title, note = "") {
  output.className = "scenario-result";
  output.innerHTML = `<div class="execution-line"><strong>${esc(result.message || title || "执行结果")}</strong>
    ${scenarioBadge(result.state || result.status)}</div>
    ${note ? `<div class="execution-note">${esc(note)}</div>` : ""}
    ${result.error ? `<div class="bad">${esc(result.error)}</div>` : ""}
    <ol class="execution-list">${(result.steps || []).map(scenarioStep).join("")}</ol>`;
}

function renderRecordingScenarioResult(result) {
  showExecution($("recordingScenarioResult"), result, "创建录像");
}
async function runCreateRecordingScenario() {
  if (!selectedStore("recordingScenarioFields")) return;
  const env = environments.find((x) => String(x.id) === $("environmentId").value);
  if (!env) return;
  if (!$("recordingScenarioWriteConfirm").checked) {
    alert("请先确认会在当前所选环境创建录像数据");
    return;
  }
  const submit = $("recordingScenarioCard").querySelector("button.scenario-run");
  if (submit.disabled) return;
  submit.disabled = true;
  $("recordingScenarioResult").textContent = "正在创建并关联录像…";
  try {
    const result = await api("/api/scenarios/create-recording/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        environment_id: env.id,
        variables: recordingScenarioVariables(),
        allow_write: true,
      }),
    });
    if (env.id !== Number($("environmentId").value)) return;
    renderRecordingScenarioResult(result);
    const id = result.variables?.recording_id;
    if (id) {
      const next = document.createElement("button");
      next.textContent = "用这条录像打点创建集锦";
      next.onclick = () => showHighlight(id);
      const button = document.createElement("button");
      button.textContent = "前往取消这条录像";
      button.className = "secondary";
      button.onclick = () => showCancelRecording(id);
      const actions = document.createElement("div");
      actions.className = "actions";
      actions.append(next, button);
      $("recordingScenarioResult").prepend(actions);
    }
  } catch (e) {
    $("recordingScenarioResult").textContent = e.message;
  } finally {
    submit.disabled = false;
    $("recordingScenarioWriteConfirm").checked = false;
  }
}
function scenarioVariables() {
  const variables = {};
  document.querySelectorAll("[data-scenario-variable]").forEach((input) => {
    if (input.value.trim()) variables[input.dataset.scenarioVariable] = typedValue(input.value);
  });
  return variables;
}
function renderScenarioResult(result) {
  showExecution($("scenarioResult"), result, "创建直播");
  if (result.state === "needs_input") {
    scenarioSessionId = result.session_id;
    renderScenario(result.missing);
    $("scenarioResult").innerHTML +=
      `<div class="write-check">场景已暂停，请补充上方字段后点击“继续场景”。</div><button onclick="continueCreateLiveScenario()">继续场景</button>`;
  } else if (result.state === "passed" || result.state === "failed") {
    scenarioSessionId = "";
  }
}
async function runCreateLiveScenario() {
  if (!selectedStore("scenarioFields")) return;
  const env = environments.find((x) => String(x.id) === $("environmentId").value);
  if (!env) return;
  if (!$("scenarioWriteConfirm").checked) {
    alert("请先确认会在当前所选环境创建预约和直播数据");
    return;
  }
  try {
    const result = await api("/api/scenarios/create-live/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ environment_id: env.id, variables: scenarioVariables(), allow_write: true }),
    });
    renderScenarioResult(result);
  } catch (e) {
    alert(e.message);
  }
}
async function continueCreateLiveScenario() {
  if (!scenarioSessionId) {
    alert("没有可继续的场景");
    return;
  }
  if (!$("scenarioWriteConfirm").checked) {
    alert("请先确认会在当前所选环境创建预约和直播数据");
    return;
  }
  try {
    const result = await api("/api/scenarios/create-live/continue", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: scenarioSessionId,
        variables: scenarioVariables(),
        allow_write: true,
      }),
    });
    renderScenarioResult(result);
  } catch (e) {
    alert(e.message);
  }
}
$("apiNavigation").onclick = event => {
  const button = event.target.closest(".category-nav");
  if (!button) return;
  currentGroup = button.dataset.group;
  currentCategory = button.dataset.category;
  resetFilters();
  openApiWorkspace();
};
async function saveEnv() {
  const id = $("environmentId").value,
    p = {
      name: $("envName").value,
      base_url: $("baseUrl").value,
      kind: $("envKind").value,
      headers: parseJson("envHeaders"),
      variables: parseJson("envVariables"),
    };
  const old = environments.find(item => String(item.id) === id);
  if (old && (old.kind !== p.kind || old.base_url !== p.base_url.replace(/\/+$/, "")) &&
      !confirm("修改地址或环境类型会清除该环境的登录资料，需要重新登录。继续保存吗？")) return;
  await api("/api/environments/" + id, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(p),
  });
  await load();
  alert("环境已保存");
}
function showTokenState(d, updateInput = true) {
  $("savedToken").value = d.masked_token || "";
  if (updateInput) $("loginUsername").value = d.username || "";
  $("restoreLogin").hidden = !d.temporary;
  const status = $("tokenStatus");
  status.className = "status" + (d.refresh_error ? " bad" : d.available ? " ready" : "");
  if (!d.username) {
    status.textContent = "尚未保存登录资料";
    return;
  }
  const mode = d.temporary ? "临时账号 · 自动登录暂停" : d.scheduled ? "正式环境 · 定时刷新" : "按需刷新";
  const mins = Math.ceil(d.remaining / 60);
  const expiry = d.available
    ? "有效至 " + new Date(d.expires_at * 1000).toLocaleString() + " · 剩余约 " + Math.floor(mins / 60) + " 小时 " + mins % 60 + " 分钟"
    : d.temporary ? "Token 失效，请手动刷新" : "Token 缺失或已过期";
  status.textContent = [mode, d.username, expiry, d.refresh_error].filter(Boolean).join(" · ");
}
async function pollLoginStatus() {
  if (!$("accountCard").classList.contains("active") || !$("environmentId").value) return;
  const version = environmentVersion;
  try {
    const d = await api("/api/auth/token/status?environment_id=" + $("environmentId").value);
    if (version === environmentVersion) showTokenState(d, false);
  } catch {
    if (version === environmentVersion) $("tokenStatus").textContent = "暂时无法获取登录状态";
  }
}
setInterval(pollLoginStatus, 30000);

async function changeLogin(path, options, message) {
  const version = environmentVersion;
  try {
    const d = await api(path, options);
    if (version !== environmentVersion) return;
    $("loginPassword").value = "";
    showTokenState(d);
    resetRecordingChoices();
    scenarioSessionId = "";
    scenarioOpenDefaults = recordingScenarioOpenDefaults = null;
    alert(message);
  } catch (e) {
    alert(e.message);
  }
}
async function acquireToken(temporary = false) {
  const username = $("loginUsername").value.trim(), password = $("loginPassword").value;
  if (!username || !password) return alert("请填写账号和密码");
  if (!temporary && !$("restoreLogin").hidden && !confirm("确认用当前填写的账号替换默认账号？")) return;
  await changeLogin("/api/auth/token", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ environment_id: Number($("environmentId").value), username, password, temporary }),
  }, temporary ? "已切换为临时账号，自动登录已暂停" : "默认账号已保存并登录");
}
function restoreLogin() {
  return changeLogin("/api/auth/token/restore?environment_id=" + $("environmentId").value,
    { method: "POST" }, "已恢复默认账号");
}
function refreshToken() {
  return changeLogin("/api/auth/token/ensure?environment_id=" + $("environmentId").value + "&force=true",
    { method: "POST" }, "Token 已刷新");
}
function clearLogin() {
  if (!confirm("确定清除当前环境的默认账号、临时账号和 Token 吗？")) return;
  return changeLogin("/api/auth/profile?environment_id=" + $("environmentId").value,
    { method: "DELETE" }, "登录资料已清除");
}
let environmentVersion = 0;
$("envKind").onchange = () => {
  const target = environments.find(env => env.kind === $("envKind").value);
  if (target) {
    $("environmentId").value = String(target.id);
  } else {
    alert("未找到对应环境，请检查环境配置");
  }
  return environmentChanged();
};

async function environmentChanged() {
  const version = ++environmentVersion;
  resetRecordingChoices();
  const env = environments.find((item) => String(item.id) === $("environmentId").value);
  if (!env) return;
  $("envName").value = env.name;
  if ($("smokeReports").classList.contains("active")) loadSmokeHistory();
  $("currentUrl").textContent = env.base_url;
  $("baseUrl").value = env.base_url;
  $("envKind").value = env.kind;
  $("envHeaders").value = JSON.stringify(env.headers || {}, null, 2);
  $("envVariables").value = JSON.stringify(env.variables || {}, null, 2);
  const switched = lastEnvironmentId !== null && lastEnvironmentId !== env.id;
  lastEnvironmentId = env.id;
  if (switched) {
    $("loginUsername").value = "";
    scenarioSessionId = "";
    scenarioOpenDefaults = null;
    $("reportAllowWrite").checked = false;
    $("loginPassword").value = "";
    closeResult();
    closeParameters();
    recordingScenarioOpenDefaults = null;
    if ($("recordingScenarioCard").classList.contains("active")) showRecordingScenarioPage();
    else if ($("scenarioCard").classList.contains("active")) showScenarioPage();
    else if (businessScenarios.some((item) => $(item.card).classList.contains("active"))) showSmokeHome();
  }
  showTokenState({});
  allRuns = [];
  renderCases();
  renderRuns([]);
  const history = api("/api/runs?environment_id=" + env.id + "&include_latest=true")
    .then((rows) => {
      if (version !== environmentVersion) return;
      allRuns = rows;
      renderCases();
      renderRuns(rows.slice(0,100));
    })
    .catch((error) => {
      if (version === environmentVersion) $("runs").textContent = "记录加载失败：" + error.message;
    });
  await history;
  if (version !== environmentVersion) return;
  const status = await api("/api/auth/token/status?environment_id=" + env.id);
  if (version !== environmentVersion) return;
  showTokenState(status);
  if (status.auto_refresh) {
    try {
      const refreshed = await api("/api/auth/token/ensure?environment_id=" + env.id, { method: "POST" });
      if (version !== environmentVersion) return;
      showTokenState(refreshed);
    } catch (error) {
      if (version !== environmentVersion) return;
      $("tokenStatus").className = "status bad";
      $("tokenStatus").textContent = "自动刷新失败：" + error.message;
    }
  }

}
async function saveCase() {
  const button = $("caseSave");
  button.disabled = true;
  try {
    const payload = {
      name: $("caseName").value.trim(),
      module: allCases.find(c => c.id === editingCaseId)?.module || "直播管理",
      category: $("caseCategory").value,
      method: $("method").value,
      path: $("path").value.trim(),
      headers: parseJson("caseHeaders"),
      params: parseJson("params"),
      body: $("body").value,
      assertions: parseJson("assertions"),
    };
    if (!payload.name || !payload.path) throw new Error("请填写用例名称和接口路径");
    const editing = editingCaseId !== null;
    await api(editing ? "/api/cases/" + editingCaseId : "/api/cases", {
      method: editing ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    currentCategory = payload.module === docModule ?
      allCases.find(c=>c.id===editingCaseId).display_category : payload.category;
    editingCaseId = null;
    resetFilters();
    await load();
    openApiWorkspace();
    alert(editing ? "接口用例已更新" : "接口用例已保存");
  } catch (e) {
    alert(e.message);
  } finally {
    button.disabled = false;
  }
}
async function syncCurrent() {
  const category = currentCategory;
  if (!confirm("同步“" + category + "”只补齐缺失的核心模板，确定继续？")) return;
  try {
    await api("/api/templates/" + currentGroup + "?overwrite=false", { method: "POST" });
    await load();
    alert("“" + category + "”接口已同步");
  } catch (error) {
    alert(error.message);
  }
}
async function runSuite() {
  const category = currentCategory;
  try {
    const d = await api("/api/suites/" + currentGroup + "/run?environment_id=" + $("environmentId").value, {
      method: "POST",
    });
    alert(`${category}查询套件：${d.passed}/${d.total} 通过`);
    await load();
  } catch (e) {
    alert(e.message);
  }
}
const pendingCases = new Set();
const recentDetails = new Map();
async function runCase(id, method, name, inputs = null) {
  if (pendingCases.has(id)) return;
  const write = !["GET", "HEAD", "OPTIONS"].includes(method);
  if (write && !confirm("确定执行“" + name + "”？该接口可能写入真实业务数据。")) return;
  pendingCases.add(id);
  renderCases();
  try {
    const d = await api(
      "/api/cases/" +
        id +
        "/run?environment_id=" +
        $("environmentId").value +
        (write ? "&allow_write=true" : ""),
      inputs ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(inputs) } : { method: "POST" },
    );
    if (d.request_params !== undefined) {
      recentDetails.set(d.id, d);
      if (recentDetails.size > 10) recentDetails.delete(recentDetails.keys().next().value);
    }
    await load();
    if (allRuns.some((row) => row.id === d.id)) openResult(d.id);
  } catch (e) {
    alert(e.message);
  } finally {
    pendingCases.delete(id);
    renderCases();
  }
}
let parameterCase = null;
function findPlaceholders(value) {
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return [...new Set([...text.matchAll(/\{\{\s*([\w.-]+)\s*\}\}/g)].map((x) => x[1]))];
}
function reservationOrderDefaults() {
  const start = new Date();
  start.setSeconds(0, 0);
  const end = new Date(start.getTime() + 60 * 60 * 1000);
  const format = (date) =>
    `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")} ${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}:00`;
  return { start_time: format(start), end_time: format(end) };
}
function parameterDefaults(c, variables) {
  const values = { ...variables };
  if (c.method === "POST") {
    const suffix = scenarioSuffix();
    const defaults = {
      "/develop/shops": {shop_name: "自动球馆" + suffix, name: "自动球馆" + suffix},
      "/develop/stores": {stores_name: "自动场地" + suffix},
      "/develop/devices": {device_name: "自动设备" + suffix},
      "/develop/servers": {server_name: "自动服务器" + suffix},
    };
    for (const [key, value] of Object.entries(defaults[c.path] || {})) {
      if (!values[key]) values[key] = value;
    }
  }
  if (c.category === "录像集锦") {
    return { tag_id: 261, video_time: 14, recording_tag_panels_id: 220, duration_start: 5,
      duration_end: 5, perspective_type: "normal_algo", highlight_name: "自动集锦", ...variables };
  }
  if (c.method === "POST" && c.path === "/develop/reservation-orders") {
    const time = reservationOrderDefaults();
    values.store_id = variables.store_id ?? "";
    values.start_time = time.start_time;
    values.end_time = time.end_time;
  }
  return values;
}
const highlightLabels = {
  recording_id: "录像 ID", highlight_name: "集锦名称", tag_id: "标签 ID",
  recording_tag_panels_id: "录像标签面板 ID", video_time: "打点位置（秒）",
  duration_start: "向前截取（秒）", duration_end: "向后截取（秒）", perspective_type: "剪辑视角",
  recording_tags_id: "打点 ID", clip_start_time: "片段开始（秒）", clip_end_time: "片段结束（秒）",
  highlight_id: "集锦 ID",
};

function openParameters(caseId) {
  const c = allCases.find((x) => x.id === caseId);
  const env = environments.find((x) => String(x.id) === $("environmentId").value);
  if (!c || !env) return;
  parameterCase = c;
  const imported = c.module === docModule;
  $("parameterModal").querySelector(".parameter-help").hidden = imported;
  $("parameterModal").querySelector(".actions button").hidden = imported;
  $("parameterModal").querySelector(".actions button:last-child").textContent = imported ? "执行本次请求" : "保存并执行";
  if (imported) return openDocInputs(c);
  const keys = findPlaceholders({ path: c.path, params: c.params, body: c.body });
  const values = parameterDefaults(c, env.variables || {});
  $("parameterTitle").textContent = c.name + " · " + c.method + " " + c.path;
  $("parameterFields").innerHTML = keys.map((key) => {
    if (c.path === "/develop/matches/check-server" && key === "server_sn")
      return '<label>服务器编号 · 预约返回的 data.server_sn（非授权码）<input required data-variable="server_sn" value="'+esc(values.server_sn ?? "")+'"></label>';
    if (c.path === "/develop/matches" && key === "auth_code")
      return '<label>预约授权码 · data.auth_code（提交到 server_sn）<input required data-variable="auth_code" autocomplete="off"></label>';
    const highlight = c.category === "录像集锦";
    const optional = highlight && key === "highlight_id" && c.path.endsWith("/tags/add-to-highlight");
    const label = highlight && Object.hasOwn(highlightLabels, key) ? highlightLabels[key] + " · " + key : key;
    const mark = !highlight ? "" : optional ? "（选填）" : ' <strong class="required-mark">* 必填</strong>';
    const hint = optional ? "留空发送 null" : "请输入 " + key;
    return `<label>${esc(label)}${mark}<input data-variable="${esc(key)}" value="${esc(values[key] ?? "")}"
      placeholder="${esc(hint)}" ${highlight && !optional ? 'required pattern=".*\\S.*"' : ""}></label>`;
  }).join("");
  attachChoices($("parameterFields"), c.path);
  $("parameterEmpty").style.display = keys.length ? "none" : "block";
  $("parameterModal").classList.add("open");
}
function closeParameters() {
  $("parameterModal").classList.remove("open");
  if (parameterCase?.module === docModule) $("parameterFields").replaceChildren();
  parameterCase = null;
}
function typedValue(value, key) {
  const v = value.trim();
  if (
    [
      "order_no",
      "order_number",
      "recording_name",
      "recording_id",
      "highlight_name",
      "perspective_type",
      "shop_name",
      "stores_name",
      "device_sn",
      "device_name",
      "server_sn",
      "matches_name",
      "auth_code",
      "voucher_code",
    ].includes(key)
  )
    return v;
  if (v === "true") return true;
  if (v === "false") return false;
  if (/^-?\d+(\.\d+)?$/.test(v)) return Number(v);
  return value;
}
async function saveParameters(execute) {
  if (!parameterCase) return;
  if (parameterCase.module === docModule) return submitDocInputs(parameterCase);
  if (execute) {
    for (const field of document.querySelectorAll("#parameterFields [required]")) {
      if (!field.reportValidity()) return;
    }
  }
  const env = environments.find((x) => String(x.id) === $("environmentId").value);
  const variables = { ...(env.variables || {}) };
  document.querySelectorAll("#parameterFields [data-variable]").forEach((input) => {
    if (input.value.trim())
      variables[input.dataset.variable] = typedValue(input.value, input.dataset.variable);
    else delete variables[input.dataset.variable];
  });
  const payload = {
    name: env.name,
    base_url: env.base_url,
    kind: env.kind,
    headers: env.headers || {},
    variables,
  };
  try {
    await api("/api/environments/" + env.id, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const c = parameterCase;
    closeParameters();
    await load();
    if (execute && String(env.id) === $("environmentId").value) await runCase(c.id, c.method, c.name);
    else alert("运行参数已保存到当前环境");
  } catch (e) {
    alert(e.message);
  }
}

function prettyBody(value) {
  if (!value) return "（响应体为空）";
  try {
    return JSON.stringify(JSON.parse(value), null, 2);
  } catch {
    return value;
  }
}
function assertionText(a) {
  if (a.type === "http_2xx") return `HTTP 2xx · 实际 ${a.actual || "未收到响应"}`;
  if (a.type === "success") return `业务 success 应为 true · 实际 ${a.actual}`;
  if (a.type === "status") return `HTTP 状态码等于 ${a.expected}（历史检查，不代表业务成功）`;
  if (a.type === "contains") return `响应包含 ${a.expected}`;
  if (a.type === "json_code") return `响应体 code 应为 ${a.expected}` + ("actual" in a ? ` · 实际 ${a.actual}` : "");
  return a.type || "未知断言";
}
function openResult(id) {
  const row = allRuns.find((x) => x.id === id);
  if (!row) {
    alert("未找到这次执行记录");
    return;
  }
  const r = { ...row, ...recentDetails.get(id) };
  const archived = r.response_body === "文档用例仅保留状态和断言结果";
  $("resultTitle").textContent =
    (r.category || "未分类") +
    " / " +
    r.case_name +
    " · " +
    (r.case_method || "") +
    " " +
    (r.case_path || "");
  $("resultStatus").textContent = r.status === "passed" ? "✓ 通过" : "✕ 失败";
  $("resultStatus").className = r.status === "passed" ? "ok" : "bad";
  $("resultHttp").textContent = r.response_status || "未收到响应";
  $("resultDuration").textContent = r.duration_ms + " ms";
  $("resultTime").textContent = r.created_at;
  $("resultUrl").textContent = r.request_url || "旧记录未保存请求地址";
  $("resultError").textContent = r.error || "";
  $("resultErrorBlock").style.display = r.error ? "block" : "none";
  let checks = [];
  try {
    checks = Array.isArray(r.assertion_results) ? r.assertion_results : JSON.parse(r.assertion_results || "[]");
  } catch {}
  if (r.status === "passed" && ((archived && !checks.length) || (checks.length === 1 && checks[0].type === "http_2xx"))) {
    $("resultStatus").textContent = "仅 HTTP 通过";
  }
  $("resultAssertions").innerHTML = checks.length
    ? checks
        .map(
          (a) =>
            `<div class="${a.passed ? "ok" : "bad"}">${a.passed ? "✓" : "✕"} ${esc(assertionText(a))}</div>`,
        )
        .join("")
    : '<span class="muted">旧记录没有保存断言明细</span>';
  $("resultHeaders").textContent = prettyBody(r.request_headers) || "旧记录未保存请求头";
  $("resultParams").textContent = r.request_params === "{}" ? "本次未发送查询参数" : prettyBody(r.request_params);
  $("resultRequestBody").textContent = r.request_body ? prettyBody(r.request_body) : "本次未发送请求体";
  $("resultBody").textContent = archived ? "历史记录未保存请求和响应正文，请重新执行查看。" : prettyBody(r.response_body);
  $("resultModal").querySelector(".request-detail").hidden = archived;
  $("resultModal").querySelector(".request-detail").open = true;
  $("resultModal").classList.add("open");
}
function closeResult() {
  $("resultModal").classList.remove("open");
}
async function copyResponse() {
  try {
    await navigator.clipboard.writeText($("resultBody").textContent);
    alert("响应内容已复制");
  } catch {
    alert("复制失败，请手动选择响应内容");
  }
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeResult();
});
async function load() {
  const [envs, cases] = await Promise.all([api("/api/environments"), api("/api/cases")]);
  environments = envs;
  await loadDirectory(cases);
  allCases = cases;
  const old = $("environmentId").value;
  $("environmentId").replaceChildren(
    ...envs.map((e) => new Option((e.kind === "prod" ? "正式" : "测试") + " · " + e.name, e.id)),
  );
  if (envs.some((e) => String(e.id) === old)) $("environmentId").value = old;
  else {
    const prod = envs.find((e) => e.kind === "prod" && e.base_url === "https://z.megashot.cn")
      ?? envs.find((e) => e.kind === "prod");
    if (prod) $("environmentId").value = prod.id;
  }
  await environmentChanged();
  $("envCount").textContent = envs.length + " 个环境";

  renderCases();
}
load().catch((e) => alert(e.message));

let highlightView = 0;
function highlightKey(env) {
  return "highlight:" + env.id + ":" + env.base_url;
}

function showViewHighlight() {
  activatePage("viewHighlightCard", "viewHighlightNav");
  const env = environments.find(e => e.id === Number($("environmentId").value));
  if (!env) return;
  let saved;
  try { saved = JSON.parse(localStorage.getItem(highlightKey(env)) || "null"); } catch {}
  const values = saved || {recording_id:"261211ozqnah", highlight_id:101, video_id:509, recording_tags_id:505, highlight_name:"随便"};
  $("viewHighlightSource").textContent = env.name + (saved ? " · 已关联本机当前环境上次剪辑任务。可修改各 ID。" : " · HAR 示例，可按当前环境修改各 ID。");
  for (const input of $("viewHighlightForm").querySelectorAll("input")) input.value = values[input.name] ?? "";
  resetRecordingChoices();
  attachChoices($("viewHighlightForm"), "");
  $("viewHighlightResult").textContent = "";
}

async function runViewHighlight(event) {
  event.preventDefault();
  const body = {environment_id:Number($("environmentId").value)};
  for (const input of event.target.querySelectorAll("input")) {
    if (input.value.trim()) body[input.name] = input.type === "number" ? input.valueAsNumber : input.value.trim();
  }
  const output = $("viewHighlightResult");
  output.textContent = "正在核对…";
  try {
    const result = await api("/api/scenarios/view-highlight/run", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
    if (body.environment_id !== Number($("environmentId").value)) return;
    showExecution(output, result, "查看打点集锦");
  } catch (error) { output.textContent = error.message; }
}

function resetHighlightLinks() {
  $("highlightTagLink").textContent = "提取打点 ID 和实际片段区间";
  $("highlightCreateLink").textContent = "复查打点 ID 和区间";
  $("highlightClipLink").textContent = "关联前两步结果，检查任务 ID";
}

async function showHighlight(expectedId = null) {
  activatePage("highlightCard", "highlightNav");
  const view = ++highlightView;
  const env = environments.find((e) => e.id === Number($("environmentId").value));
  const form = $("highlightForm");
  form.reset();
  resetHighlightLinks();
  const values = {highlight_name:"随便", recording_tag_panels_id:222, video_time:10};
  for (const input of form.querySelectorAll("input:not([type=checkbox])")) {
    if (input.name !== "recording_id" && values[input.name] != null) input.value = values[input.name];
  }
  $("highlightEnv").textContent = "当前环境：" + $("environmentId").selectedOptions[0]?.text +
    " · 请确认录像可剪辑，标签和面板 ID 与该录像匹配。";
  $("highlightResult").className = "scenario-result muted";
  $("highlightResult").textContent = "场景仅检查任务下发，不等待视频处理完成。";
  const source = $("highlightSource");
  const field = form.elements.recording_id;
  resetRecordingChoices();
  attachChoices(form, "");
  let edited = false;
  field.oninput = () => {
    edited = true;
    form.elements.existing_tag.value = "";
    source.textContent = "使用手动填写的录像 ID，请确认录像已可剪辑。";
    form.elements.confirm_write.checked = false;
  };
  field.value = "261211ozqnah";
  source.textContent = "正在关联当前环境的录像…";
  if (!env) {
    source.textContent = "请先选择执行环境。";
    return;
  }
  try {
    const target = await api("/api/scenarios/cancel-recording?environment_id=" + env.id);
    if (edited || view !== highlightView || env.id !== Number($("environmentId").value)) return;
    if (target.status !== "ready" || !target.recording_id || target.base_url !== env.base_url ||
        (expectedId && String(target.recording_id) !== String(expectedId))) {
      source.textContent = "未关联到当前录像，已填入 HAR 示例，请核对录像、面板和标签 ID。";
      return;
    }
    field.value = target.recording_id;
    field.dispatchEvent(new Event("change"));
    if (field.value !== "261211ozqnah") form.elements.existing_tag.value = "";
    form.elements.confirm_write.checked = false;
    source.textContent = `已关联「创建录像」的结果：${target.name}（ID ${target.recording_id}）。可改填其他录像 ID。`;
  } catch {
    if (!edited && view === highlightView) source.textContent = "读取关联录像失败，请手动填写录像 ID。";
  }
}

async function runHighlight(event) {
  event.preventDefault();
  const form = $("highlightForm");
  const button = $("highlightSubmit");
  if (button.disabled || !form.reportValidity()) return;
  if (form.elements.duration_start.valueAsNumber + form.elements.duration_end.valueAsNumber <= 0) {
    $("highlightResult").textContent = "向前和向后截取时长不能同时为 0 秒。";
    return;
  }
  const view = highlightView;
  const output = $("highlightResult");
  const payload = { environment_id: Number($("environmentId").value), allow_write: form.elements.confirm_write.checked };
  for (const input of form.querySelectorAll("input:not([type=checkbox])")) {
    if (!input.value.trim()) continue;
    payload[input.name] = input.type === "number" ? input.valueAsNumber : input.value.trim();
  }
  const env = environments.find(e => e.id === payload.environment_id);
  payload.extra_points = [];
  for (const line of $("extraPoints").value.split(/\n/)) {
    if (!line.trim()) continue;
    const parts = line.trim().split(/[,，\s]+/).map(Number);
    if (parts.length !== 4 || !parts.every(Number.isInteger)) {
      output.textContent = "每行追加打点须填写四个整数";
      return;
    }
    const [tag_id, video_time, duration_start, duration_end] = parts;
    payload.extra_points.push({tag_id, video_time, duration_start, duration_end});
  }
  button.disabled = true;
  resetHighlightLinks();
  output.className = "scenario-result muted";
  output.textContent = "正在执行，请勿重复提交…";
  try {
    const result = await api("/api/scenarios/create-highlight/run", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (view !== highlightView || payload.environment_id !== Number($("environmentId").value)) return;
    const link = result.linked;
    if (link.recording_tags_id) {
      $("highlightTagLink").textContent = `打点 ${link.recording_tags_id} · ${link.clip_start_time}–${link.clip_end_time} 秒`;
    }
    if (link.clips) $("highlightCreateLink").textContent = "打点 ID：" + link.clips.map(c => c.recording_tags_id).join("、");
    if (result.status === "passed" && env) {
      try {
        localStorage.setItem(highlightKey(env), JSON.stringify({recording_id: link.recording_id,
          recording_tags_id: link.recording_tags_id, highlight_name: payload.highlight_name, highlight_id: link.highlight_id}));
      } catch { result.message += " 浏览器未保存关联，请手动填写查看参数。"; }
    }
    if (link.task_id) $("highlightClipLink").textContent = "任务 ID：" + link.task_id;
    for (const [index, element] of ["highlightTagLink", "highlightCreateLink", "highlightClipLink"].entries()) {
      const step = [result.steps.find(s => s.name === "录像打点 1"),
        result.steps.filter(s => s.name.startsWith("复查打点")).pop(),
        result.steps.find(s => s.name === "下发集锦剪辑任务")][index];
      if (!step) $(element).textContent = "未执行";
      else if (step.status !== "passed") $(element).textContent = step.error || "执行失败";
    }
    showExecution(output, result, "打点创建集锦",
      `录像 ${link.recording_id} · 打点 ${link.recording_tags_id ?? "—"} · 片段 ${link.clip_start_time ?? "—"}–${link.clip_end_time ?? "—"} 秒\n` +
      `集锦 ID：${link.highlight_id ?? "—"} · 任务 ID：${link.task_id ?? "—"}`);
  } catch (error) {
    if (view === highlightView) output.textContent = error.message;
  } finally {
    button.disabled = false;
    form.elements.confirm_write.checked = false;
  }
}
