function ordinaryScenarios() {
  const definitions = [
    ...[["group", "群组"], ["role", "角色"], ["user", "用户"], ["panel", "面板"]].flatMap(([key, label]) => [
      ["create-" + key, "创建" + label, "填写参数 → 创建" + label + " → 记录返回 ID 并复查"],
      ["delete-" + key, "删除" + label, "关联本账号创建的" + label + " → 核对 ID → 删除并复查"],
    ]),
    ["create-shop", "单独创建球馆", "创建球馆 → 保存本次球馆 ID → 复查列表"],
    ["visible-query", "可见区域全部查询", "页面列表 → 录像详情及打点 → 下载任务 → 集锦详情及视频"],
    ["create-server", "创建服务器", "选择球馆和场地 → 创建服务器 → 核对服务器 ID"],
    ["delete-server", "删除服务器", "筛选云端或本地服务器 → 核对目标 → 删除并复查"],
    ["delete-shop", "单独删除球馆", "关联单独创建的球馆 → 确认球馆 → 删除并复查"],
    ["delete-highlight", "删除集锦", "剪辑完成后先查看打点集锦 → 按集锦 ID 删除 → 复查列表"],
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
  const creating = action.startsWith("create-");
  const server = action === "create-server";
  const user = action === "create-user";
  const relation = {"create-user":"角色", "create-panel":"群组", "create-role":"权限"}[action];
  const deleting = action.startsWith("delete-");
  const cloud = action.endsWith("-server") ?
    '<label>服务器类型<select name="is_clound"><option value="1">云服务器</option><option value="0">本地服务器</option></select></label>' : "";
  section.innerHTML = `<form>
    <div class="section-title">
      <h2>${title}</h2>
      ${deleting ? '<button type="button" class="secondary" name="refreshTargets">刷新列表</button>' : ""}
    </div>
    <p class="account-note">${esc(env.name)} · ${esc(env.base_url)}</p>
    <p>${flow}</p><div class="parameter-fields">${cloud}
    ${creating && !server ? `<label>${user ? "用户名" : title.slice(2) + "名称"}<input name="resourceName" autocomplete="off" required></label>
      ${user ? `<label>初始密码<input type="password" autocomplete="new-password" name="password" required></label>
      <label>昵称<input name="nickname"></label><label>手机号<input name="phone" type="tel"></label>
      <label>短信通知<select name="notify"><option value="0">关闭</option><option value="1">开启</option></select></label>` : ""}
      ${["create-group","create-role","create-user"].includes(action) ? '<label>描述<input name="description"></label>' : ""}
      ${action === "create-panel" ? '<label>面板布局<input type="number" min="1" name="layout" value="8" required></label>' : ""}
      ${relation ? `<label>关联${relation}（可多选）<select multiple size="6" name="relations" ${user ? "required" : ""}></select></label>` : ""}` : ""}
    ${server ? `<label>服务器名称<input name="server_name" required></label>
      <label>服务器编号<input name="server_sn" required autocomplete="off"></label>
      <label>球馆<input name="shop_id" type="number" min="1" required></label>
      <label>场地<input name="store_id" type="number" min="1" required></label>
      <label>区域<select name="is_overseas"><option value="0">国内</option><option value="1">海外</option></select></label>
      <label>测试服务器<select name="is_test"><option value="0">否</option><option value="1">是</option></select></label>` : ""}
    ${deleting ? '<label>本账号通过场景创建的记录（最近创建在前）<select required name="target"></select></label>' : ""}
    </div><button type="submit">开始${title}</button></form><div class="scenario-result" aria-live="polite"></div>`;
  const form = section.querySelector("form");
  const output = section.querySelector(".scenario-result");
  const submit = form.querySelector('[type="submit"]');
  const fields = form.elements;
  const current = () => form.isConnected && String(env.id) === $("environmentId").value;
  if (server) attachChoices(form, "/develop/servers");
  if (relation) {
    submit.disabled = true;
    output.textContent = "正在查询可用" + relation;
    api(`/api/ordinary/${action}/choices?environment_id=${env.id}`).then(rows => {
      if (!current()) return;
      for (const row of rows) {
        const option = new Option(row.name + " · " + row.id, row.id);
        option.selected = Boolean(row.required);
        option.disabled = Boolean(row.required);
        fields.relations.add(option);
      }
      output.textContent = rows.length ? "" : "暂无可用" + relation;
      submit.disabled = user && !rows.length;
    }).catch(error => { output.textContent = error.message; });
  }
  let version = 0;
  async function loadTargets(previousVersion) {
    const request = ++version;
    const select = fields.target;
    fields.refreshTargets.disabled = true;
    fields.refreshTargets.textContent = "刷新中…";
    select.replaceChildren(new Option("正在查询…", ""));
    submit.disabled = true;
    try {
      const rows = await api(`/api/ordinary/${action}/targets?environment_id=${env.id}&is_clound=${fields.is_clound?.value ?? 1}`);
      if (!current() || request !== version) return;
      select.replaceChildren(new Option(rows.length ? "请选择删除目标" : "请先完成对应创建场景", ""));
      for (const row of rows) {
        const option = new Option(row.name + " · ID " + row.id, row.id);
        option.dataset.name = row.name;
        option.dataset.version = row.version;
        select.add(option);
      }
      if (previousVersion) {
        select.selectedIndex = rows.findIndex(row => row.version === previousVersion) + 1;
      } else if (rows.length) select.selectedIndex = 1;
      submit.disabled = !rows.length;
    } catch (error) {
      if (current() && request === version) select.replaceChildren(new Option(error.message, ""));
    } finally {
      if (request === version) {
        fields.refreshTargets.disabled = false;
        fields.refreshTargets.textContent = "刷新列表";
      }
    }
  }
  if (deleting) {
    fields.refreshTargets.onclick = () => loadTargets(fields.target.selectedOptions[0]?.dataset.version);
    if (fields.is_clound) fields.is_clound.onchange = () => loadTargets();
    loadTargets();
  }
  form.onsubmit = async event => {
    event.preventDefault();
    if (!current() || submit.disabled) return;
    const payload = {environment_id: env.id};
    if (creating || deleting) {
      const target = deleting ? fields.target.selectedOptions[0].text : (server ? fields.server_name : fields.resourceName).value;
      if (!confirm(`${env.name} · ${env.base_url}\n确认${title}「${target}」？`)) return;
      payload.allow_write = true;
      if (fields.is_clound) payload.is_clound = Number(fields.is_clound.value);
      if (creating && !server) {
        payload.name = fields.resourceName.value;
        payload.description = fields.description?.value || "";
        if (relation) payload.ids = Array.from(fields.relations.selectedOptions, item => Number(item.value));
        if (fields.layout) payload.layout_type = Number(fields.layout.value);
        if (user) Object.assign(payload, {password: fields.password.value, nickname: fields.nickname.value,
          phone: fields.phone.value, notify: fields.notify.value === "1"});
      }
      if (server) Object.assign(payload, {
        server_sn: fields.server_sn.value, server_name: fields.server_name.value,
        shop_id: Number(fields.shop_id.value), store_id: Number(fields.store_id.value),
        is_overseas: fields.is_overseas.value === "1", is_test: Number(fields.is_test.value)
      });
      if (deleting) Object.assign(payload, {
        version: fields.target.selectedOptions[0].dataset.version, target_id: Number(fields.target.value), target_name: fields.target.selectedOptions[0].dataset.name
      });
    }
    const controls = [...form.elements].filter(control => !control.disabled);
    controls.forEach(control => control.disabled = true);
    output.textContent = "正在执行…";
    try {
      const result = await api("/api/scenarios/" + action + "/run", {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)
      });
      showExecution(output, result, title);
    } catch (error) {
      output.textContent = error.message;
    } finally {
      if (user) fields.password.value = "";
      controls.forEach(control => control.disabled = false);
      if (deleting && current()) loadTargets();
    }
  };
}
