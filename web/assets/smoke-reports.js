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

async function openHistoryRemoval(kind) {
  const env = $("environmentId");
  const environment_id = Number(env.value);
  const scope = env.selectedOptions[0].text;
  const reports = kind === "reports";
  const title = reports ? "历史报告" : "执行记录";
  const hint = reports ? "同时删除对应的本地报告文件，保留执行记录和生成中的报告。" :
    "仅删除本地执行记录，保留已生成的报告和业务数据。";
  const url = "/api/smoke-reports/history/" + kind;
  const dialog = $("historyRemoval");
  const list = $("removalList");
  const all = $("removalAll");
  const submit = $("removalSubmit");
  const cancel = $("removalCancel");
  $("removalTitle").textContent = "删除" + title + " · " + scope;
  $("removalHint").textContent = hint;
  list.textContent = "正在加载…";
  all.checked = all.indeterminate = cancel.disabled = false;
  all.disabled = submit.disabled = true;
  submit.textContent = "删除所选";
  cancel.onclick = () => dialog.close();
  const controller = new AbortController();
  dialog.onclose = () => controller.abort();
  dialog.oncancel = null;
  dialog.showModal();
  try {
    const rows = await api(url + "?environment_id=" + environment_id, {signal: controller.signal});
    if (!dialog.open || controller.signal.aborted) return;
    list.innerHTML = rows.map(row => {
      const status = smokeLabels[row.status] || (row.status === "completed" ? "已生成" : "失败");
      return `<label><input type="checkbox" value="${esc(row.id)}"><span>${esc(row.name)}
        <small>${new Date(row.started * 1000).toLocaleString()} · ${status}</small></span></label>`;
    }).join("") || '<p class="muted">当前环境暂无可删除项</p>';
    list.scrollTop = 0;
    const boxes = Array.from(list.querySelectorAll("input"));
    const selected = () => boxes.filter(box => box.checked).map(box => box.value);
    function update() {
      const count = selected().length;
      all.indeterminate = count > 0 && count < boxes.length;
      all.checked = count > 0 && count === boxes.length;
      submit.disabled = !count;
      submit.textContent = `删除所选（${count} / ${boxes.length}）`;
    }
    all.disabled = !boxes.length;
    all.onchange = () => {
      for (const box of boxes) box.checked = all.checked;
      update();
    };
    list.onchange = update;
    update();
    submit.onclick = async () => {
      const ids = selected();
      if (!ids.length || !confirm(`确认删除「${scope}」的 ${ids.length} 条${title}？\n${hint}删除后无法恢复。`)) return;
      dialog.oncancel = e => e.preventDefault();
      cancel.disabled = submit.disabled = all.disabled = true;
      for (const box of boxes) box.disabled = true;
      submit.textContent = "正在删除…";
      try {
        const result = await api(url, {
          method: "DELETE", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({environment_id, ids}),
        });
        dialog.close();
        if (Number(env.value) === environment_id) await loadSmokeHistory(reports);
        if (result.file_errors) alert(`已删除记录，但有 ${result.file_errors} 个报告目录未清理，请检查文件占用和权限。`);
      } catch (error) {
        dialog.close();
        alert(error.message);
      }
    };
  } catch (error) {
    if (!controller.signal.aborted) list.textContent = error.message;
  }
}
