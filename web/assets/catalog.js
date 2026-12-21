let docs = [], pageSnapshot;
const byEndpoint = new Map();
const endpoint = c => c.method.toUpperCase()+" "+c.path.replace(/\/+$/, "").replace(/\{+[\w.-]+\}+/g, "{}");

async function loadDirectory(cases) {
  [docs, pageSnapshot] = await Promise.all([api("/api/catalog"),api("/assets/page-observations.json").catch(()=>null)]);
  byEndpoint.clear();
  for (const d of docs) if (d.name !== "xxx") byEndpoint.set(endpoint(d),d);
  const counts = new Map();
  for (const c of cases) {
    if (!c.display_category) throw new Error("请重启本地平台以加载合并后的接口目录");
    counts.set(c.display_category,(counts.get(c.display_category)||0)+1);
    c.doc = byEndpoint.get(endpoint(c));
    c.pages = c.method === "GET" ? Object.entries(pageSnapshot?.links || {}).filter(([,links])=>links[c.path]) : [];
    c.matchShared = c.display_category !== "直播列表" && c.pages.some(([page])=>page==="直播列表");
    if (c.matchShared) counts.set("直播列表",(counts.get("直播列表")||0)+1);
  }
  document.querySelectorAll("[data-extra]").forEach(el=>el.remove());
  for (const [key,name] of Object.entries(groupCategory)) {
    if (key.startsWith("extra")) delete groupCategory[key];
    else $("count-"+key).textContent = counts.get(name)||0;
  }
  $("count-all").textContent = cases.length;
  let i = 0;
  for (const name of [...counts.keys()].sort((a,b)=>a.localeCompare(b,"zh"))) {
    if (Object.values(groupCategory).includes(name)) continue;
    const key = "extra"+i++;
    groupCategory[key] = name;
    const button = document.createElement("button");
    button.className = "nav category-nav";
    Object.assign(button.dataset,{group:key,category:name,extra:"1"});
    button.innerHTML = esc(name)+' <span class="count">'+counts.get(name)+'</span>';
    $("apiNavigation").append(button);
    const option = new Option(name,name);
    option.dataset.extra = "1";
    $("caseCategory").append(option);
  }
  currentGroup = Object.keys(groupCategory).find(k=>groupCategory[k]===currentCategory) || "all";
  currentCategory = groupCategory[currentGroup];
  $("apiNavigation").querySelectorAll(".category-nav").forEach(el=>el.classList.toggle("active",el.dataset.group===currentGroup));
}

function pageDetails(d) {
  if (!d.observed) return "";
  const shape = pageSnapshot.schema[d.path];
  const calls = Object.entries(d.observed).map(([action,keys])=>action+"："+(keys.join("、")||"无查询参数"));
  const missing = [...new Set(Object.values(d.observed).flat())].filter(k=>!d.query.some(f=>f.name===k));
  const note = d.onlyLocal ? "本地用例，当前文档目录未收录" :
    missing.length ? "文档未列参数："+missing.join("、") : "实测查询字段均在文档中";
  const order = ["/develop/recording-order","/develop/recording-orders"].includes(d.path)
    ? "直播订单使用单数路径和 order_number、matches_name，录像订单使用复数路径和 order_no、recording_name。" : "";
  return [d.sourceGroup+" / "+d.sourceName, ...calls, note, order,
    "HTTP 200 · 业务码 200",
    shape.fields.length ? "data 字段："+shape.fields.join("、") : "",
    shape.items.length ? "列表项字段（节选）："+shape.items.join("、") : ""]
    .filter(Boolean).map(line=>"<p>"+esc(line)+"</p>").join("");
}
const docModule = "云导播后台文档";
const share = "https://s.apifox.cn/142802b9-bcb0-4400-9d8e-b3ddc6eb10c0/";

function docFields(fields, prefix = "") {
  return fields.map(f => {
    const name = prefix + f.name;
    const nested = f.fields || f.items?.fields || [];
    return `<li><code>${esc(name)}</code> · ${esc(f.type)} ${f.required === null ? "必填性未标注" : f.required ? '<b class="required-mark">必填</b>' : "选填"}
      ${nested.length ? "<ul>" + docFields(nested, name + (f.items ? "[]." : ".")) + "</ul>" : ""}</li>`;
  }).join("");
}


function caseDocumentation(c) {
  if (!c.doc && !c.pages.length) return "";
  const d = c.doc || {onlyLocal:true,query:[],headers:[],body:[],name:c.name,path:c.path};
  const observations = c.pages.map(([page,links])=>pageDetails({...d,sourceGroup:page,
    sourceName:d.name,observed:links[c.path]})).join("");
  const path = Array.from(d.path.matchAll(/\{([^}]+)\}/g), m=>({name:m[1],type:"path",required:true}));
  const sections = [["路径",path],["查询",d.query],["请求头",d.headers],["请求体 · " + d.format,d.body]];
  return observations + (d.onlyLocal ? "" : `<p><a href="${share}${d.doc}" target="_blank" rel="noopener">查看 Apifox 原文 ↗</a></p>`) +
    sections.filter(([,fields])=>fields.length).map(([title,fields])=>
      `<strong>${esc(title)}</strong><ul>${docFields(fields)}</ul>`).join("") +
    (d.inferred ? "<p>文档仅提供请求示例，字段类型由示例推断。执行时请填写完整 JSON。</p>" : "") +
    (d.alternatives ? "请求体二选一：" + esc(d.alternatives.join(" / ")) : "");
}

function openDocInputs(c) {
  const d = c.doc || {query:[],body:[],headers:[]};
  const keys = findPlaceholders({path:c.path, headers:c.headers, params:c.params, body:c.body});
  const optional = d.query.filter(f=>!f.required && !(f.name in c.params) && !keys.includes(f.name));
  keys.push(...new Set(optional.map(f=>f.name)));
  $("parameterTitle").textContent = c.name + " · 选填项留空不发送，执行后显示脱敏请求和响应";
  $("parameterFields").innerHTML = keys.filter(key=>key!=="token").map(key=>{
    const info = [...d.body,...d.query,...d.headers].find(f=>f.name.replace(/[^\w.-]/g,"_")===key);
    const type = key==="request_body" ? "JSON" : info?.type || "string";
    const privateInput = /password|secret|token|key/i.test(key);
    const required = !optional.some(f=>f.name===key);
    return `<label>${esc(key)} · ${esc(type)} ${required ? '<strong class="required-mark">* 必填</strong>' : "选填"}
      <input ${required?"required":""} autocomplete="off" type="${privateInput?"password":"text"}"
        data-key="${esc(key)}" data-kind="${esc(type)}" placeholder="${type==="JSON"?"完整 JSON 请求体":"请输入参数"}"></label>`;
  }).join("");
  attachChoices($("parameterFields"), c.path);
  $("parameterEmpty").style.display = $("parameterFields").children.length ? "none" : "block";
  $("parameterModal").classList.add("open");
}

function submitDocInputs(c) {
  const inputs = Object.create(null);
  for (const select of $("parameterFields").querySelectorAll("select[required]")) {
    if (!select.reportValidity()) return;
  }
  for (const input of $("parameterFields").querySelectorAll("input")) {
    const {key,kind} = input.dataset;
    if (!input.reportValidity()) return;
    let value = input.value;
    if (!input.required && !value.trim()) continue;
    if (kind !== "string") {
      try { value = JSON.parse(value); } catch { return alert(key + " 请按 " + kind + " 格式填写"); }
      if ((kind==="integer" && !Number.isInteger(value)) || (kind==="array" && !Array.isArray(value)) ||
          (["boolean","number"].includes(kind) && typeof value!==kind) ||
          (kind==="object" && (!value || typeof value!=="object" || Array.isArray(value)))) {
        return alert(key + " 需要 " + kind);
      }
    }
    inputs[key] = value;
  }
  closeParameters();
  $("parameterFields").replaceChildren();
  return runCase(c.id,c.method,c.name,inputs);
}
