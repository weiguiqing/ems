/** 码+名下拉：展示与过滤统一（客户码 A139、角色码等）。输 139 可命中 A139。 */

export type CodeNameItem = {
  id?: string
  code?: string
  name?: string
  label?: string
}

export function codeNameLabel(c: CodeNameItem): string {
  const code = String(c.code || c.id || '').trim()
  const name = String(c.name || c.label || '').trim()
  if (!code) return name || '—'
  if (!name || name.toUpperCase() === code.toUpperCase()) return code
  if (name.toUpperCase().startsWith(code.toUpperCase())) return name
  return `${code} · ${name}`
}

export function codeNameMatches(c: CodeNameItem, raw: string): boolean {
  const q = String(raw || '').trim().toLowerCase()
  if (!q) return true
  const code = String(c.code || c.id || '').trim().toLowerCase()
  const name = String(c.name || c.label || '').trim().toLowerCase()
  const id = String(c.id || '').trim().toLowerCase()
  const strip = (s: string) => s.replace(/^[a-z]+/i, '')
  const qStrip = strip(q)
  const codeStrip = strip(code)
  return (
    code.includes(q) ||
    name.includes(q) ||
    id.includes(q) ||
    (!!qStrip && (codeStrip === qStrip || codeStrip.startsWith(qStrip) || code.includes(qStrip)))
  )
}
