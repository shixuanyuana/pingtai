import fs from "node:fs/promises";
import { FileBlob, SpreadsheetFile, Workbook } from "@oai/artifact-tool";

process.stdin.setEncoding("utf8");
let input = "";
for await (const chunk of process.stdin) input += chunk;
const data = JSON.parse(input);
const book = Workbook.create();
const titles = ["场景结果", "接口步骤"];
const states = ["通过","失败","异常","跳过"];
const font = {name:"Microsoft YaHei",size:10,color:"#152F50"};
const safe = x => typeof x === "string" && /^[=+@-]/.test(x) ? "'" + x : x;
const details = [];
for (const row of data.steps) {
  for (const col of [9, 10]) {
    const value = row[col];
    if (value.length <= 350 && !value.includes("\n")) continue;
    const start = details.length + 2;
    const parts = value.match(/[\s\S]{1,450}/gu);
    parts.forEach((part, i) => details.push([
      row[0], row[1], row[2], col === 9 ? "请求参数" : "响应正文", i + 1, part
    ]));
    row[col] = "完整内容见长报文第 " + start + "–" + (details.length + 1) + " 行\n" +
      Array.from(parts[0]).slice(0, 160).join("").replace(/\s+/g," ") + (value.length > 160 ? "…" : "");
  }
}
for (let k=0;k<2;k++) {
  const list = k ? data.steps : data.rows;
  const headers = k ? ["序号","场景","步骤序号","接口步骤","结果","HTTP","业务码","耗时 (ms)","方法及请求地址","请求参数","响应正文","请求时间","请求标识"] :
    ["序号","场景","结果","耗时 (ms)","未通过或跳过的原因"];
  const widths = k ? [82,188,105,380,100,90,95,115,460,390,400,225,308] : [82,205,100,115,490];
  const sheet = book.worksheets.add(titles[k]);
  const range = ref => sheet.getRange(ref);
  const last = k ? "N":"F", col = k ? "F":"D", end = list.length+7;
  sheet.showGridLines=false;
  range("A1").format.columnWidth=2;
  widths.forEach((w,i)=>sheet.getCell(0,i+1).format.columnWidthPx=w);
  const all = range("B2:"+last+end);
  all.format.font=font;
  all.format.verticalAlignment="center";
  all.format.rowHeight=21;
  range("B2").values=[["赛事云导播冒烟测试    Jenkins #"+data.number+"    "+data.status]];
  range("B2:"+last+"2").format.borders={bottom:{style:"thin",color:"#AAC2E5"}};
  range("B2").format.font={...font,size:14,bold:true};
  range("B2").format.rowHeight=30;
  range("B3").values=[[titles[k]]];
  range("C3").values=[[data.meta+(data.incomplete?"    记录与计划不一致":"")]];
  range("B4").format.rowHeight=7;
  range("B5:F5").values=[["合计",...states]];
  range("B5:F5").format.fill="#EAF1FA";
  range("B5:F6").format.horizontalAlignment="left";
  range("B6:F6").format.font={...font,bold:true};
  const refs=col+"8:"+col+end;
  range("B7:"+last+"7").values=[headers];
  if (list.length) {
    range("B6:F6").formulas=[["=COUNTA("+refs+")",...["C","D","E","F"].map(c=>"=COUNTIF("+refs+","+c+"5)")]];
    const body=range("B8:"+last+end);
    body.values=list.map(row=>row.map(safe));
    const table=sheet.tables.add("B7:"+last+end,true,k?"Requests":"Scenarios");
    table.style="TableStyleLight1";
    table.showFilterButton=true;
    body.format.font=font;
    for (const c of (k?["B","D","G","H","I"]:["B","E"])) range(c+"8:"+c+end).format.horizontalAlignment="right";
    if(k) range("J8:N"+end).format.wrapText=true;
    const desc=k?"E":"F";
    range(desc+"8:"+desc+end).format.wrapText=true;
    list.forEach((r,i)=>{
      const n=Math.max(...(k?[3,8,9,10,12]:[4]).map(idx=>
        Math.ceil(String(r[idx]).replace(/[^\x00-\x7F]/g,"xx").length/(k?36:52))));
      if(n>1) sheet.getCell(i+7,1).format.rowHeight=Math.min(405,20*n);
    });
    for(const [key,color,fill] of [["失败","#AA2029","#FCE9EB"],["跳过","#935008","#FFF3DC"],["异常","#803891","#F7EDFF"]])
      range(refs).conditionalFormats.add("containsText",{text:key,format:{fill,font:{bold:true,color}}});
  } else range("B6:F6").values=[[0,0,0,0,0]];
  range("B7:"+last+"7").values=[headers];
  range("B7:"+last+"7").format={fill:"#193A63",font:{...font,bold:true,color:"#FFFFFF"},horizontalAlignment:"center",verticalAlignment:"center",rowHeight:24};
  sheet.freezePanes.freezeRows(7);
}
if (details.length) {
  const sheet = book.worksheets.add("长报文");
  const end = details.length + 1;
  const range = sheet.getRange("A1:F" + end);
  range.values = [["场景序号","场景","步骤序号","字段","分段","内容"], ...details.map(row=>row.map(safe))];
  const table = sheet.tables.add("A1:F" + end, true, "Messages");
  table.style = "TableStyleLight1";
  table.showFilterButton = true;
  range.format.font = font;
  range.format.verticalAlignment = "center";
  [105,205,105,110,80,850].forEach((w,i)=>sheet.getCell(0,i).format.columnWidthPx=w);
  sheet.getRange("F2:F" + end).format.wrapText = true;
  sheet.getRange("A1:F1").format = {fill:"#193A63",font:{...font,bold:true,color:"#FFFFFF"},rowHeight:24};
  details.forEach((r,i)=>{
    const lines = r[5].split("\n").reduce((n,s)=>n+1+Math.floor(s.replace(/[^\x00-\x7F]/g,"xx").length/90),0);
    sheet.getCell(i+1,0).format.rowHeight = Math.min(405,20*lines+10);
  });
  sheet.freezePanes.freezeRows(1);
}
book.recalculate();
await (await SpreadsheetFile.exportXlsx(book)).save("report.xlsx");
const check=await SpreadsheetFile.importXlsx(await FileBlob.load("report.xlsx"));
for(const [k,name] of titles.entries()){
  const list=k?data.steps:data.rows;
  const values=check.worksheets.getItem(name).getRange("B6:F6").values[0];
  const expected=[list.length,...states.map(x=>list.filter(row=>row[k?4:2]===x).length)];
  if(values.some((v,i)=>v!==expected[i])) throw Error("counts "+values+" expected "+expected);
  if(process.argv[2]){
    const img=await book.render({sheetName:name,range:k?"J7:N14":"A1:F16",scale:1,format:"png"});
    await fs.writeFile(process.argv[2]+k+".png",new Uint8Array(await img.arrayBuffer()));
  }
}
