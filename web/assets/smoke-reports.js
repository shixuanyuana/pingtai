let smokeVersion = 0;
let smokeTimer;
const smokeLabels = { passed: "通过", failed: "失败", skipped: "待补充", error: "错误" };

function showSmokeReports() {
  setWorkspace("smoke");
  activatePage("smokeReports", "smokeReportsNav");
  $("workspaceTitle").textContent = "场景冒烟测试 / Allure 报告";
  $("workspaceDescription").textContent = "汇总已执行的场景，生成报告不会再次调用业务接口。";
  $("smokeBack").classList.remove("workspace-hidden");
  loadSmokeHistory();
}

function smokeSelection() {
  return Array.from(document.querySelectorAll("#smokeRuns input:checked"), (input) => input.value);
}

function updateSmokeSelection() {
  const count = smokeSelection().length;
  $("exportSmoke").disabled = !count;
  $("exportSmoke").textContent = count ? `生成 Allure 报告（${count}）` : "生成 Allure 报告";
}

function renderSmokeRuns(runs) {
  const seen = new Set();
  const rows = runs.map((run) => {
    const checked = !seen.has(run.path);
    seen.add(run.path);
    const steps = run.request_response["步骤"].map((step) =>
      `<li>${esc(step.name)} · ${smokeLabels[step.status]} · HTTP ${step.http_status ?? "—"} · 业务码 ${step.business_code ?? "—"}</li>`
    ).join("");
    return `<tr>
      <td><label><input type="checkbox" value="${esc(run.id)}" ${checked ? "checked" : ""}> ${esc(run.name)}</label></td>
      <td>${esc(run.request_response["执行时间"])}</td>
      <td class="${run.status === "passed" ? "ok" : run.status === "skipped" ? "muted" : "bad"}">${smokeLabels[run.status]}</td>
      <td>${run.duration_ms} ms</td>
      <td>${esc(run.reason)}${steps ? `<details><summary>查看步骤</summary><ol>${steps}</ol></details>` : ""}</td>
    </tr>`;
  });
  $("smokeRuns").innerHTML = rows.length
    ? `<table><thead><tr><th>选择场景</th><th>执行时间</th><th>结果</th><th>耗时</th><th>详情</th></tr></thead><tbody>${rows.join("")}</tbody></table>`
    : '<div class="empty">当前环境暂无记录。请先在「全部业务场景」中执行场景。</div>';
  $("smokeRuns").onchange = updateSmokeSelection;
  updateSmokeSelection();
}

function renderSmokeReports(reports) {
  $("smokeHistory").innerHTML = reports.map((report) => {
    const id = encodeURIComponent(report.id);
    const link = (url, title) => `<a target="_blank" rel="noopener" href="${url}">${title}</a>`;
    const ready = report.status === "completed";
    return `<div class="smoke-report-row"><div>${esc(report.category)}
      <p class="muted">${new Date(report.created_at * 1000).toLocaleString()}</p></div>
      <div class="actions">
      ${report.allure_available ? link("/reports/" + id + "/allure/index.html", "查看 Allure ↗") : ""}
      ${link("/reports/" + id, "查看汇总")}
      ${ready ? link("/api/reports/" + id + "/download?format=html", "HTML") +
        link("/api/reports/" + id + "/download?format=zip", "ZIP") : report.status === "running" ? "生成中…" : "导出失败"}
      </div>${report.error ? `<p class="bad">${esc(report.error)}</p>` : ""}</div>`;
  }).join("") || '<p class="muted">暂无报告，勾选执行记录即可生成。</p>';
}

async function loadSmokeHistory(reportsOnly = false) {
  clearTimeout(smokeTimer);
  const version = ++smokeVersion;
  const env = $("environmentId");
  if (!reportsOnly) {
    $("exportSmoke").disabled = true;
    $("smokeRuns").replaceChildren();
    $("smokeHistory").replaceChildren();
    $("smokeScope").textContent = env.selectedOptions[0]?.text + " · 最近 100 次执行，默认勾选各场景最新一次";
    $("smokeNotice").textContent = "正在读取记录…";
  }
  try {
    const data = await api("/api/smoke-reports?environment_id=" + env.value);
    if (version !== smokeVersion) return;
    $("smokeNotice").textContent = "";
    if (!reportsOnly) renderSmokeRuns(data.runs);
    renderSmokeReports(data.reports);
    if (data.reports.some((r) => r.status === "running")) {
      smokeTimer = setTimeout(() => {
        if ($("smokeReports").classList.contains("active")) loadSmokeHistory(true);
      }, 2500);
    }
  } catch (error) {
    if (version === smokeVersion) $("smokeNotice").textContent = error.message;
  }
}

async function exportSmokeReport() {
  clearTimeout(smokeTimer);
  const version = ++smokeVersion;
  $("exportSmoke").disabled = true;
  $("smokeNotice").textContent = "正在提交报告…";
  try {
    await api("/api/smoke-reports", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ environment_id: Number($("environmentId").value), run_ids: smokeSelection() }),
    });
    if (version !== smokeVersion) return;
    updateSmokeSelection();
    await loadSmokeHistory(true);
    if ($("smokeReports").classList.contains("active")) $("smokeHistory").scrollIntoView({block: "nearest"});
  } catch (error) {
    if (version !== smokeVersion) return;
    $("smokeNotice").textContent = error.message;
    updateSmokeSelection();
  }
}
