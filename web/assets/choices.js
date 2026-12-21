const resourceFields = {
  shop_id: ["shops", "球馆"], store_id: ["stores-options", "场地"],
  stores_id: ["stores-options", "场地"], device_id: ["devices", "设备"],
  recording_id: ["recordings", "录像"], match_id: ["matches", "直播"],
  matches_id: ["matches", "直播"], reservation_id: ["reservations", "预约"]
};

function attachChoices(container, path) {
  const env = $("environmentId").value;
  const entity = path.split("/")[2];
  const resources = {...resourceFields};
  if (entity === "reservation-orders" || entity === "recording-orders") {
    resources.order_no = resources.order_number = [entity, "订单"];
  }
  const fields = [...container.querySelectorAll("input")];
  const keyOf = input => input.dataset.variable || input.dataset.key || input.name;
  const shop = fields.find(input => keyOf(input) === "shop_id");
  const store = fields.find(input => ["stores_id","store_id"].includes(keyOf(input)));
  for (const input of fields) {
    const key = keyOf(input);
    const ref = key === "id" ? Object.values(resources).find(([source]) =>
      source === (entity === "stores" ? "stores-options" : entity) && !source.endsWith("-orders")) : resources[key];
    let template = ["stores_status","stores_type","field_type"].includes(key) ||
      (key === "status" && entity === "shops") ? $("venueForm").elements[key] : null;
    const flag = /^(is_director|is_resolution|is_multiple|auto_device_config|auto_server_config|obs_record_enable|is_data_analysis|auto_clip_enable|is_overseas|is_aliyun|is_clound)$/.test(key);
    const visibility = ["mini_scan_visible","public_live","public_recording"].includes(key);
    if (!ref && !template && !flag && !visibility) continue;
    const select = document.createElement("select");
    select.setAttribute("aria-label", ref?.[1] || template?.parentElement.firstChild.textContent || key);
    input.before(select);
    const required = input.required;
    function showManual(manual) {
      input.style.display = manual ? "" : "none";
      input.required = required && manual;
      select.required = required && !manual;
    }
    showManual(false);
    const setValue = value => {
      input.value = value;
      input.dispatchEvent(new Event("input", {bubbles:true}));
      input.dispatchEvent(new Event("change", {bubbles:true}));
    };
    select.onchange = () => {
      const manual = select.value === "__manual";
      showManual(manual);
      if (manual) input.focus();
      else setValue(select.value);
    };
    if (!ref) {
      select.add(new Option("请选择", ""));
      if (template) {
        for (const option of template.options) select.add(option.cloneNode(true));
      } else {
        const boolean = input.dataset.kind === "boolean" || ["true","false"].includes(input.value);
        const values = visibility ? ["yes","no"] : boolean ? ["true","false"] : ["1","0"];
        select.add(new Option(visibility ? "公开" : "开启", values[0]));
        select.add(new Option(visibility ? "不公开" : "关闭", values[1]));
      }
      select.add(new Option("手动填写", "__manual"));
      select.value = [...select.options].some(o => o.value === input.value) ? input.value : "__manual";
      showManual(select.value === "__manual");
      continue;
    }
    const [source, title] = ref;
    input.placeholder = "请输入" + title + (title === "订单" ? "编号" : " ID");
    select.add(new Option("正在加载" + title, ""));
    select.setAttribute("aria-busy", "true");
    const parent = source === "stores-options" ? shop : source === "devices" ? store : null;
    if (parent) parent.addEventListener("change", () => setValue(""));
    api("/api/parameter-options/" + source + "?environment_id=" + encodeURIComponent(env)).then(rows => {
      if (!select.isConnected || env !== $("environmentId").value) return;
      function refresh() {
        const valid = rows.filter(row => !parent?.value ||
          String(source === "devices" ? row.store : row.shop) === parent.value);
        select.replaceChildren(new Option(valid.length ? "请选择" + title : "暂无匹配记录，可手填", ""));
        for (const row of valid) {
          const option = new Option((row.label || title) + " · " + row.value + (row.disabled ? "（停用）" : ""), row.value);
          select.add(option);
        }
        select.add(new Option("手动填写 ID 或编号", "__manual"));
        select.removeAttribute("aria-busy");
        select.value = input.value && !valid.some(r => r.value === input.value) ? "__manual" : input.value;
        showManual(select.value === "__manual");
      }
      refresh();
      parent?.addEventListener("change", refresh);
      input.onchange = refresh;
    }).catch(() => {
      if (!select.isConnected || env !== $("environmentId").value) return;
      select.replaceChildren(new Option(title + "查询失败", ""), new Option("手动填写 ID 或编号", "__manual"));
      select.removeAttribute("aria-busy");
      select.value = input.value ? "__manual" : "";
      showManual(Boolean(input.value));
    });
  }
}

function resetRecordingChoices() {
  for (const form of [$("highlightForm"), $("viewHighlightForm")]) {
    const field = form.elements.recording_id;
    const select = field.previousElementSibling;
    if (select?.matches("select")) {
      field.required = field.required || select.required;
      select.remove();
    }
    field.onchange = null;
    field.style.display = "";
  }
}
