function renderRuns(runs) {
  $("runs").innerHTML = runs.length
    ? "<table><tr><th>时间</th><th>目录</th><th>用例</th><th>结果</th><th>状态码</th><th>操作</th></tr>" +
      runs
        .map(
          (r) =>
            `<tr><td>${esc(r.created_at)}</td><td>${esc(r.category || "-")}</td><td>${esc(r.case_name)}</td><td class="${r.status === "passed" ? "ok" : "bad"}">${r.status === "passed" ? "通过" : "失败"}</td><td>${r.response_status || "-"}</td><td><button class="result-btn" onclick="openResult(${r.id})">查看结果</button></td></tr>`,
        )
        .join("") +
      "</table>"
    : '<div class="empty">暂无运行记录</div>';
}

function resetFilters() {
  $("caseOrigin").value = "";
  $("caseMethod").value = "";
  document.getElementById("caseSearch").value = "";
  document.getElementById("caseFilter").value = "";
  renderCases();
}
function pinned(c) {
  return c.name === "直播预约-创建预约" && c.method === "POST" && c.path === "/develop/reservation-orders";
}
function renderCases() {
  const cases = allCases.filter((c) => currentGroup === "all" || c.display_category === currentCategory ||
    (currentGroup === "match" && c.matchShared));
  const builtIn = currentGroup !== "all" && !currentGroup.startsWith("extra");
  $("apiTopline").querySelector(".actions").style.display = builtIn ? "" : "none";
  const current = $("reportScope").querySelector('[value="current"]');
  current.disabled = currentGroup === "all" || !cases.some(c=>c.module==="直播管理");
  if (current.disabled && $("reportScope").value === "current") $("reportScope").selectedIndex = -1;
  const origin = $("caseOrigin").value;
  const latest = new Map();
  for (const run of allRuns) if (!latest.has(run.case_id)) latest.set(run.case_id, run);
  const method = $("caseMethod").value;
  const statuses = cases.map(c => latest.get(c.id)?.status);
  $("metricTotal").textContent = cases.length;
  $("metricPassed").textContent = statuses.filter(s => s === "passed").length;
  $("metricFailed").textContent = statuses.filter(s => s && s !== "passed").length;
  $("metricNone").textContent = statuses.filter(s => !s).length;
  const search = $("caseSearch").value.trim().toLowerCase(),
    filter = $("caseFilter").value;
  const visible = cases
    .filter((c) => {
      const status = latest.get(c.id)?.status || "none";
      return (
        (!method || method === c.method) && (!filter || filter === status) &&
        (!origin || origin === (c.module === docModule ? "doc" : "core")) &&
        [c.name, c.method, c.path,c.category,c.display_category,c.doc?.name||"",
          ...Object.keys(c.params), ...c.pages.map(([page])=>page), c.permission_label || "",
          ...[...(c.doc?.query||[]),...(c.doc?.body||[])].map(f=>f.name)].some((value) => value.toLowerCase().includes(search))
      );
    })
    .sort((a, b) => {
      const methodOrder = (item) => ["GET", "HEAD", "OPTIONS"].includes(item.method) ? 0 : 1;
      return methodOrder(a) - methodOrder(b) || Number(pinned(b)) - Number(pinned(a)) || b.id - a.id;
    });
  $("currentCategory").textContent = currentCategory;
  $("caseHeading").textContent = currentGroup === "all" ? currentCategory : currentCategory + "接口";
  if (currentGroup === "match") $("caseHeading").textContent += "（含共享查询，批量仅运行本目录核心用例）";
  $("caseTotal").textContent = visible.length + " / " + cases.length + " 条用例";
  if (!visible.length) {
    $("cases").innerHTML =
      '<div class="empty">' +
      (cases.length ? "没有匹配的接口，请重置筛选。" : "当前目录为空，可同步目录或新增用例。") +
      "</div>";
    return;
  }
  $("cases").innerHTML =
    `<table><thead><tr><th>接口 / 请求路径</th><th>断言</th><th>最近结果</th><th>操作</th></tr></thead>
 <tbody>${visible.map((c) => caseRow(c, latest.get(c.id))).join("")}</tbody></table>`;
}
function caseRow(c, run) {
  const passed = run?.status === "passed";
  const legacy = c.category === "直播订单" && c.path.startsWith("/develop/recording-orders");
  return `<tr data-id="${c.id}">
 <td><div class="case-name"><span class="verb" data-method="${esc(c.method)}">${esc(c.method)}</span><div><strong>${esc(c.name)}</strong> ${c.requires_super_admin ? '<span class="permission-badge" title="'+esc(c.permission_note)+'">超管权限</span>' : ""} ${legacy ? '<small>旧用例 · 测试站此路径用于录像订单</small>' : ""}<div class="endpoint"><code>${esc(c.path)}</code></div>${c.doc || c.pages.length ? '<details class="case-doc"><summary>'+(c.pages.length?"实测记录与参数":"接口文档")+'</summary><div></div></details>' : ""}</div></div></td>
 <td><small>${esc(c.display_category)} · ${c.module===docModule?"补充":"核心"}</small>${c.module===docModule?"默认校验":"断言 "}${c.assertions.length || c.module!==docModule ? c.assertions.length+" 条":""}</td>
 <td>${run ? `<button data-action="result" class="outcome ${passed ? "ok" : "bad"}" aria-label="查看结果，${passed ? "通过" : "失败"}">${passed ? "✓ 通过" : "× 失败"} ↗</button><small>${run.duration_ms} ms</small>` : '<span class="muted">未执行</span>'}</td>
 <td><div class="case-actions"><button class="secondary" data-action="edit">编辑</button>${c.module===docModule ? "" : '<button class="secondary" data-action="params">填写参数</button>'}<button data-action="execute" ${pendingCases.has(c.id) ? "disabled" : ""}>${pendingCases.has(c.id) ? "执行中…" : c.module===docModule ? "填写参数并执行" : "执行"}</button></div></td></tr>`;
}
document.getElementById("cases").addEventListener("click", (event) => {
  const button = event.target.closest("[data-action]");
  if (!button) return;
  const c = allCases.find((item) => item.id === Number(button.closest("tr").dataset.id));
  if (!c) return;
  switch (button.dataset.action) {
    case "edit":
      return editCase(c.id);
    case "params":
      return openParameters(c.id);
    case "execute":
      return c.module === docModule ? openParameters(c.id) : runCase(c.id, c.method, c.name);
    case "result":
      return openResult(allRuns.find((r) => r.case_id === c.id).id);
  }
});
document.getElementById("caseSearch").oninput = renderCases;
document.getElementById("caseFilter").onchange = renderCases;
document.getElementById("resetFilters").onclick = resetFilters;

document.getElementById("caseOrigin").onchange = renderCases;

document.getElementById("cases").addEventListener("toggle", event => {
  const panel = event.target;
  if (!panel.open || !panel.matches(".case-doc")) return;
  const target = panel.querySelector("div");
  if (target.childNodes.length) return;
  const item = allCases.find(c => c.id === Number(panel.closest("tr").dataset.id));
  if (item) target.innerHTML = caseDocumentation(item);
}, true);

document.getElementById("caseMethod").onchange = renderCases;
