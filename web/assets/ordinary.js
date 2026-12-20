function ordinaryScenarios() {
  const definitions = [
    ["create-server", "创建服务器", "选择球馆和场地 → 创建服务器 → 核对服务器 ID"],
    ["delete-server", "删除服务器", "筛选云端或本地服务器 → 核对目标 → 删除并复查"],
    ["delete-shop", "单独删除球馆", "查询球馆 → 确认指定球馆 → 删除并复查"],
    ["delete-highlight", "删除集锦", "选择集锦 → 按集锦 ID 删除 → 复查列表"],
    ["page-query", "网页页面查询", "依次检查直播、录像、球馆、设备、用户和凭证等页面的 28 组查询"],
  ];
  return definitions.map(([action, title, flow]) => {
    const card = action + "Card";
    const nav = action + "Nav";
    const button = document.createElement("button");
    button.id = nav;
    button.className = "nav";
    button.textContent = title;
    const section = document.createElement("section");
    section.className = "card scenario-only";
    section.id = card;
    document.querySelector("main .grid").append(section);
    $("deviceDeleteNav").parentElement.append(button);
    const open = () => {
      activatePage(card, nav);
      renderOrdinary(section, action, title, flow);
    };
    button.onclick = open;
    return {card, nav, title, flow, open};
  });
}

function renderOrdinary(section, action, title, flow) {
  const env = environments.find(item => String(item.id) === $("environmentId").value);
  if (!env) return;
  const creating = action === "create-server";
  const deleting = action.startsWith("delete-");
  const cloud = action.endsWith("-server") ?
    '<label>服务器类型<select name="is_clound"><option value="1">云服务器</option><option value="0">本地服务器</option></select></label>' : "";
  section.innerHTML = `<h2>${title}</h2><p class="account-note">${esc(env.name)} · ${esc(env.base_url)}</p>
    <p>${flow}</p><form><div class="parameter-fields">${cloud}
    ${creating ? `<label>服务器名称<input name="server_name" required></label>
      <label>服务器编号<input name="server_sn" required autocomplete="off"></label>
      <label>球馆<input name="shop_id" type="number" min="1" required></label>
      <label>场地<input name="store_id" type="number" min="1" required></label>
      <label>区域<select name="is_overseas"><option value="0">国内</option><option value="1">海外</option></select></label>
      <label>测试服务器<select name="is_test"><option value="0">否</option><option value="1">是</option></select></label>` : ""}
    ${deleting ? '<label>删除目标（当前列表前 20 条）<select required name="target"></select></label><button type="button" class="secondary">刷新列表</button>' : ""}
    </div><button type="submit">开始${title}</button></form><div class="scenario-result" aria-live="polite"></div>`;
  const form = section.querySelector("form");
  const output = section.querySelector(".scenario-result");
  const submit = form.querySelector('[type="submit"]');
  const fields = form.elements;
  const current = () => form.isConnected && String(env.id) === $("environmentId").value;
  if (creating) attachChoices(form, "/develop/servers");
  let version = 0;
  async function loadTargets() {
    const request = ++version;
    const select = fields.target;
    select.replaceChildren(new Option("正在查询…", ""));
    submit.disabled = true;
    try {
      const rows = await api(`/api/ordinary/${action}/targets?environment_id=${env.id}&is_clound=${fields.is_clound?.value ?? 1}`);
      if (!current() || request !== version) return;
      select.replaceChildren(new Option(rows.length ? "请选择删除目标" : "暂无记录", ""));
      for (const row of rows) {
        const option = new Option(row.name + " · ID " + row.id, row.id);
        option.dataset.name = row.name;
        select.add(option);
      }
      submit.disabled = !rows.length;
    } catch (error) {
      if (current() && request === version) select.replaceChildren(new Option(error.message, ""));
    }
  }
  if (deleting) {
    form.querySelector('[type="button"]').onclick = loadTargets;
    if (fields.is_clound) fields.is_clound.onchange = loadTargets;
    loadTargets();
  }
  form.onsubmit = async event => {
    event.preventDefault();
    if (!current() || submit.disabled) return;
    const payload = {environment_id: env.id};
    if (creating || deleting) {
      const target = deleting ? fields.target.selectedOptions[0].text : fields.server_name.value;
      if (!confirm(`${env.name} · ${env.base_url}\n确认${title}「${target}」？`)) return;
      payload.allow_write = true;
      if (fields.is_clound) payload.is_clound = Number(fields.is_clound.value);
      if (creating) Object.assign(payload, {
        server_sn: fields.server_sn.value, server_name: fields.server_name.value,
        shop_id: Number(fields.shop_id.value), store_id: Number(fields.store_id.value),
        is_overseas: fields.is_overseas.value === "1", is_test: Number(fields.is_test.value)
      });
      if (deleting) Object.assign(payload, {
        target_id: Number(fields.target.value), target_name: fields.target.selectedOptions[0].dataset.name
      });
    }
    const controls = [...form.elements].filter(control => !control.disabled);
    controls.forEach(control => control.disabled = true);
    output.textContent = "正在执行…";
    try {
      const result = await api("/api/scenarios/" + action + "/run", {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)
      });
      output.innerHTML = `<strong>${result.status === "passed" ? "通过" : "未通过"} · ${esc(result.message || title)}</strong>` +
        result.steps.map(step => `<p>${step.status === "passed" ? "通过" : "失败"} · ${esc(step.name)} · HTTP ${step.http_status} · 业务码 ${step.business_code ?? "无"} · ${step.duration_ms} ms</p>`).join("");
    } catch (error) {
      output.textContent = error.message;
    } finally {
      controls.forEach(control => control.disabled = false);
      if (deleting && current()) loadTargets();
    }
  };
}
