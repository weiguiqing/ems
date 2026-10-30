/** 生成 Excel 可直接打开的表格文件（SpreadsheetML）。 */

function xmlEscape(value: unknown) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function cellXml(value: string | number | null | undefined) {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return `<Cell><Data ss:Type="Number">${value}</Data></Cell>`
  }
  return `<Cell><Data ss:Type="String">${xmlEscape(value ?? '')}</Data></Cell>`
}

function sheetXml(name: string, headers: string[], rows: (string | number | null | undefined)[][]) {
  const safeName = xmlEscape(name).slice(0, 31) || '明细'
  const head = `<Row>${headers.map((h) => cellXml(h)).join('')}</Row>`
  const body = rows.map((row) => `<Row>${row.map((c) => cellXml(c)).join('')}</Row>`).join('')
  return `<Worksheet ss:Name="${safeName}"><Table>${head}${body}</Table></Worksheet>`
}

function safeFilename(filename: string) {
  const base = (filename || 'export').replace(/[\\/:*?"<>|]+/g, '_').trim() || 'export'
  return base.toLowerCase().endsWith('.xls') ? base : `${base}.xls`
}

function triggerDownload(filename: string, xmlBody: string) {
  const name = safeFilename(filename)
  // BOM 便于 Excel 正确识别 UTF-8
  const blob = new Blob(['\uFEFF', xmlBody], { type: 'application/vnd.ms-excel;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.rel = 'noopener'
  a.style.display = 'none'
  document.body.appendChild(a)
  a.click()
  // 延迟释放，避免部分浏览器下载未启动就被 revoke
  window.setTimeout(() => {
    a.remove()
    URL.revokeObjectURL(url)
  }, 1500)
}

export function downloadExcel(
  filename: string,
  headers: string[],
  rows: (string | number | null | undefined)[][],
  sheetName = '明细',
) {
  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<?mso-application progid="Excel.Sheet"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
 xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
${sheetXml(sheetName, headers, rows)}
</Workbook>`
  triggerDownload(filename, xml)
}

/** 多工作表导出（如 SMT / DIP / 组装 各一表） */
export function downloadExcelSheets(
  filename: string,
  sheets: Array<{
    name: string
    headers: string[]
    rows: (string | number | null | undefined)[][]
  }>,
) {
  const body = (sheets.length ? sheets : [{ name: '明细', headers: [], rows: [] }])
    .map((s) => sheetXml(s.name || '明细', s.headers || [], s.rows || []))
    .join('')
  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<?mso-application progid="Excel.Sheet"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
 xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
${body}
</Workbook>`
  triggerDownload(filename, xml)
}
