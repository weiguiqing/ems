function i(e){return String(e!=null?e:"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;")}function a(e){return typeof e=="number"&&Number.isFinite(e)?`<Cell><Data ss:Type="Number">${e}</Data></Cell>`:`<Cell><Data ss:Type="String">${i(e!=null?e:"")}</Data></Cell>`}function m(e,o,r){const s=i(e).slice(0,31)||"明细",n=`<Row>${o.map(c=>a(c)).join("")}</Row>`,t=r.map(c=>`<Row>${c.map(p=>a(p)).join("")}</Row>`).join("");return`<Worksheet ss:Name="${s}"><Table>${n}${t}</Table></Worksheet>`}function d(e){const o=(e||"export").replace(/[\\/:*?"<>|]+/g,"_").trim()||"export";return o.toLowerCase().endsWith(".xls")?o:`${o}.xls`}function l(e,o){const r=d(e),s=new Blob(["\uFEFF",o],{type:"application/vnd.ms-excel;charset=utf-8"}),n=URL.createObjectURL(s),t=document.createElement("a");t.href=n,t.download=r,t.rel="noopener",t.style.display="none",document.body.appendChild(t),t.click(),window.setTimeout(()=>{t.remove(),URL.revokeObjectURL(n)},1500)}function f(e,o,r,s="明细"){const n=`<?xml version="1.0" encoding="UTF-8"?>
<?mso-application progid="Excel.Sheet"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
 xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
${m(s,o,r)}
</Workbook>`;l(e,n)}function h(e,o){const s=`<?xml version="1.0" encoding="UTF-8"?>
<?mso-application progid="Excel.Sheet"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
 xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
${(o.length?o:[{name:"明细",headers:[],rows:[]}]).map(n=>m(n.name||"明细",n.headers||[],n.rows||[])).join("")}
</Workbook>`;l(e,s)}export{h as a,f as d};
