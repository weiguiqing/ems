/**
 * 景立创智能助手 · 系统操作手册知识库
 * 源文件：./knowledge/系统操作手册.md（与 EMS/_docs 同步）
 */
import handbookRaw from './knowledge/系统操作手册.md?raw'

export interface KbChunk {
  id: string
  title: string
  keywords: string[]
  answer: string
  path?: string
  pathLabel?: string
}

/** 标题关键词 → 页面跳转 */
const TITLE_ROUTE: { match: RegExp; path: string; label: string }[] = [
  { match: /扫码入库|物料入库/, path: '/warehouse/material-inbounds/scan', label: '打开扫码入库' },
  { match: /货品库存|查库存/, path: '/master/goods', label: '打开货品库存' },
  { match: /销售出库/, path: '/shipping/issues', label: '打开销售出库' },
  { match: /发货/, path: '/shipping/deliveries', label: '打开发货单' },
  { match: /物料齐套|齐套|锁料/, path: '/planning/mc-workbench', label: '打开 MC 工作台' },
  { match: /排产计划|生产指挥台/, path: '/planning/pmc-schedule', label: '打开生产指挥台' },
  { match: /采购计划/, path: '/planning/purchase-plan', label: '打开采购计划' },
  { match: /采购单/, path: '/purchase/orders', label: '打开采购单' },
  { match: /加工单/, path: '/production/orders', label: '打开加工单' },
  { match: /领料/, path: '/warehouse/material', label: '打开领料' },
  { match: /成品入库/, path: '/production/fg-receipt', label: '打开成品入库' },
  { match: /生产检验|建QA|品质.*生产/, path: '/production/qa', label: '打开生产检验' },
  { match: /来料检验|采购来料/, path: '/purchase/inspect', label: '打开来料检验' },
  { match: /BOM/, path: '/master/boms', label: '打开 BOM 清单' },
  { match: /财务|对账|核销|关账/, path: '/finance/so-recon', label: '打开财务对账' },
  { match: /智能中心|PMC智能体|智能体/, path: '/agents/center', label: '打开智能中心' },
  { match: /销售订单|建单|确认销售/, path: '/sales/orders/board', label: '打开销售订单' },
  { match: /端到端|主链|全流程/, path: '/agents/center', label: '打开智能中心' },
]

function stripMd(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/^\|.*\|$/gm, (row) =>
      row
        .split('|')
        .map((c) => c.trim())
        .filter((c) => c && !/^[-:]+$/.test(c))
        .join(' · '),
    )
    .replace(/^>\s?/gm, '')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[*_`~]/g, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}

function truncate(text: string, max = 900): string {
  if (text.length <= max) return text
  const cut = text.slice(0, max)
  const last = Math.max(cut.lastIndexOf('\n'), cut.lastIndexOf('。'), cut.lastIndexOf('；'))
  const body = (last > max * 0.5 ? cut.slice(0, last + 1) : cut).trim()
  return `${body}\n\n……（手册还有后续，可再问更具体的步骤）`
}

function routeFor(title: string, body: string): { path?: string; pathLabel?: string } {
  const hay = `${title}\n${body}`
  for (const r of TITLE_ROUTE) {
    if (r.match.test(hay)) return { path: r.path, pathLabel: r.label }
  }
  return {}
}

function keywordsFrom(title: string, body: string): string[] {
  const base = title
    .replace(/^[0-9.、\s]+/, '')
    .replace(/[（(].*?[）)]/g, ' ')
    .split(/[\s/·、,，：:]+/)
    .map((s) => s.trim())
    .filter((s) => s.length >= 2)

  const extras: string[] = []
  const probes = [
    '扫码入库',
    '审核',
    '反审',
    '反审核',
    '过账',
    'BOM',
    '单板',
    '组装',
    '齐套',
    '缺料',
    '领料',
    '发料',
    '加工单',
    '下达',
    '销售订单',
    '确认订单',
    'MRP',
    '采购',
    '委外',
    '发货',
    '出库',
    '入库',
    '库存',
    '货主',
    '客供',
    '品质',
    '判定',
    '财务',
    '关账',
    '核销',
    '智能中心',
    '智能体',
    '库管王',
    '登录',
    '密码',
    '菜单',
    '主链',
    '全流程',
    '工序',
    '过站',
    '货品库存',
  ]
  const hay = `${title}\n${body}`
  for (const p of probes) {
    if (hay.includes(p)) extras.push(p)
  }
  return [...new Set([...base, ...extras])]
}

function parseHandbook(md: string): KbChunk[] {
  const lines = md.replace(/\r\n/g, '\n').split('\n')
  const chunks: KbChunk[] = []
  let title = ''
  let buf: string[] = []
  let idx = 0

  const flush = () => {
    if (!title) return
    const rawBody = buf.join('\n').trim()
    if (!rawBody || title === '目录') {
      title = ''
      buf = []
      return
    }
    const plain = stripMd(rawBody)
    if (plain.length < 20) {
      title = ''
      buf = []
      return
    }
    const route = routeFor(title, plain)
    idx += 1
    chunks.push({
      id: `kb-${idx}`,
      title: title.replace(/^[0-9.、\s]+/, '').trim() || title,
      keywords: keywordsFrom(title, plain),
      answer: truncate(`${title.replace(/^#+\s*/, '')}\n\n${plain}`),
      ...route,
    })
    title = ''
    buf = []
  }

  for (const line of lines) {
    const h = /^(#{2,3})\s+(.+)$/.exec(line)
    if (h) {
      flush()
      title = h[2].trim()
      continue
    }
    if (title) buf.push(line)
  }
  flush()
  return chunks
}

export const HANDBOOK_CHUNKS: KbChunk[] = parseHandbook(handbookRaw)

export function scoreChunk(q: string, chunk: KbChunk): number {
  const text = q.toLowerCase()
  let score = 0
  for (const kw of chunk.keywords) {
    const k = kw.toLowerCase()
    if (text.includes(k)) score += k.length >= 4 ? 3 : 2
  }
  const shortTitle = chunk.title.replace(/[？?]/g, '').toLowerCase().slice(0, 6)
  if (shortTitle && text.includes(shortTitle)) score += 2
  // 问答里常见「怎么」「如何」不加权；主链类问题抬高
  if (/全流程|端到端|主链|一张单|从头到尾/.test(text) && /主链|端到端|全流程/.test(chunk.title)) {
    score += 8
  }
  return score
}

export function searchHandbook(question: string): { chunk: KbChunk; score: number }[] {
  const q = question.trim()
  if (!q) return []
  return HANDBOOK_CHUNKS.map((chunk) => ({ chunk, score: scoreChunk(q, chunk) }))
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
}
