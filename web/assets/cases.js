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
  document.getElementById("caseSearch").value = "";
  document.getElementById("caseFilter").value = "";
  renderCases();
}
function pinned(c) {
  return c.name === "直播预约-创建预约" && c.method === "POST" && c.path === "/develop/reservation-orders";
}
function renderCases() {
  const cases = allCases.filter((c) => c.module === "直播管理" && c.category === currentCategory);
  const latest = new Map();
  for (const run of allRuns) if (!latest.has(run.case_id)) latest.set(run.case_id, run);
  const search = $("caseSearch").value.trim().toLowerCase(),
    filter = $("caseFilter").value;
  const visible = cases
    .filter((c) => {
      const status = latest.get(c.id)?.status || "none";
      return (
        (!filter || filter === status) &&
        [c.name, c.method, c.path].some((value) => value.toLowerCase().includes(search))
      );
    })
    .sort((a, b) => Number(pinned(b)) - Number(pinned(a)));
  $("currentCategory").textContent = currentCategory;
  $("caseHeading").textContent = currentCategory + "接口";
  $("caseTotal").textContent = visible.length + " / " + cases.length + " 个接口";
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
  return `<tr data-id="${c.id}">
 <td><strong>${esc(c.name)}</strong><div class="endpoint"><span class="tag ${c.method === "GET" ? "" : "post"}">${esc(c.method)}</span> <code>${esc(c.path)}</code></div></td>
 <td>${c.assertions.length} 条</td>
 <td>${run ? `<button data-action="result" class="outcome ${passed ? "ok" : "bad"}" aria-label="查看结果，${passed ? "通过" : "失败"}">${passed ? "✓ 通过" : "× 失败"} ↗</button><small>${run.duration_ms} ms</small>` : '<span class="muted">暂无记录</span>'}</td>
 <td><div class="case-actions"><button class="secondary" data-action="edit">编辑</button><button class="secondary" data-action="params">填写参数</button><button data-action="execute" ${pendingCases.has(c.id) ? "disabled" : ""}>${pendingCases.has(c.id) ? "执行中…" : "执行"}</button></div></td></tr>`;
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
      return runCase(c.id, c.method, c.name);
    case "result":
      return openResult(allRuns.find((r) => r.case_id === c.id).id);
  }
});
document.getElementById("caseSearch").oninput = renderCases;
document.getElementById("caseFilter").onchange = renderCases;
document.getElementById("resetFilters").onclick = resetFilters;
