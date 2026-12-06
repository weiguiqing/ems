/** 景立创 EMS 操作问答：短 FAQ + 《系统操作手册》知识库匹配（本地，不调用大模型） */

import { HANDBOOK_CHUNKS, searchHandbook, type KbChunk } from './handbookKb'

export interface FaqEntry {
  id: string
  keywords: string[]
  title: string
  answer: string
  path?: string
  pathLabel?: string
}

export const FAQ_ENTRIES: FaqEntry[] = [
  {
    id: 'scan-inbound',
    keywords: ['扫码入库', '扫码', '入库', '客户库', '条码入库', '物料入库'],
    title: '扫码入库怎么做？',
    answer:
      '打开「仓储 → 物料入库」，点「扫码入库」。先选客户货主，再扫物料条码；默认数量为 1，条码带数量时会按条码写入该行。扫完后生成待审核入库单，点「审核」后库存才会增加。已审核单据要改，须先「反审核」。',
    path: '/warehouse/material-inbounds/scan',
    pathLabel: '打开扫码入库',
  },
  {
    id: 'inbound-hub',
    keywords: ['物料入库', '手工入库', 'excel入库', '导入入库'],
    title: '物料入库入口在哪？',
    answer:
      '左侧「仓储 → 物料入库」。日常优先用扫码入库；也可用手工录入或 Excel 导入。一律先锁定客户，再入该客户专用库。审核通过才加库存。',
    path: '/warehouse/material-inbounds',
    pathLabel: '打开物料入库',
  },
  {
    id: 'audit',
    keywords: ['审核', '反审', '反审核', '过账', '草稿', '单据状态'],
    title: '审核 / 反审核怎么用？',
    answer:
      '多数单据有「审核」与「反审核」。草稿/待审核可改；审核（过账/确认）后库存或状态生效，一般不能直接改，需先反审核再改、再审。系统不会自动过账，也不会回写库管王。',
  },
  {
    id: 'export',
    keywords: ['导出', 'excel', '下载', '查看单据'],
    title: '单据怎么查看 / 导出？',
    answer:
      '在对应列表打开单据详情即可查看。详情页通常有导出按钮，可导出当前单据或明细到 Excel，便于对账或留档。',
  },
  {
    id: 'bom',
    keywords: ['bom', 'BOM', '单板', '组装', '分类', '物料清单'],
    title: 'BOM 单板 / 组装怎么分？',
    answer:
      '打开「资料 → BOM清单」。列表可按「单板 / 组装」筛选；详情页可改 BOM 类型。同步主数据时会尝试自动推断类型；历史数据已做过回填。',
    path: '/master/boms',
    pathLabel: '打开 BOM 清单',
  },
  {
    id: 'sales-order',
    keywords: ['销售订单', '下单', '单板订单', '成品订单', '返修', '自购料'],
    title: '销售订单在哪下？',
    answer:
      '左侧「销售」：单板订单、成品订单、返修订单、自购料订单。建单后按流程确认；确认后由 PMC/计划继续跟进，关键节点仍需人工审核。',
    path: '/sales/orders/board',
    pathLabel: '打开单板订单',
  },
  {
    id: 'shipping',
    keywords: ['发货', '出货', '发货单', '销售出库', '出库'],
    title: '发货 / 出库怎么走？',
    answer:
      '「仓储 → 发货单」做发货单据；「销售出库」做出库。保存后按页面按钮审核。已审核要改先反审核。',
    path: '/shipping/deliveries',
    pathLabel: '打开发货单',
  },
  {
    id: 'kitting',
    keywords: ['齐套', '缺料', '锁料', '物料齐套'],
    title: '齐套 / 缺料看哪里？',
    answer:
      '「订单进度」齐套列点「锁料」可看齐料明细并锁帐占库。AI/智能中心只提醒，不自动发料、不锁库过账。',
    path: '/planning/mc-workbench',
    pathLabel: '打开订单进度齐套',
  },
  {
    id: 'pick',
    keywords: ['领料', '发料', '生产领料'],
    title: '生产领料在哪？',
    answer:
      '「生产 → 领料」。按加工单 BOM 应领确认发料；确认才动库存。智能提示不会替你点确认。',
    path: '/warehouse/material',
    pathLabel: '打开领料',
  },
  {
    id: 'mo',
    keywords: ['加工单', '生产单', '下达', '生产进度', '订单进度'],
    title: '加工单 / 订单进度？',
    answer:
      '「生产 → 加工单」下达与跟进；「订单进度」看整单进度与过站。工序页（SMT、插件、ICT 等）用于扫码过站。',
    path: '/production/orders',
    pathLabel: '打开加工单',
  },
  {
    id: 'plan',
    keywords: ['排产计划', '生产指挥台', '采购计划', 'pmc', 'PMC', '计划'],
    title: '计划 / PMC 入口？',
    answer:
      '左侧「PMC」：生产指挥台（含原排产计划下达）、物料齐套、采购计划、采购单、委外计划等。销售确认后由计划侧推进；关键确认仍由人点。',
    path: '/planning/pmc-schedule',
    pathLabel: '打开生产指挥台',
  },
  {
    id: 'agent',
    keywords: ['智能中心', '智能体', '助手', '催办', '待办'],
    title: '智能中心是干什么的？',
    answer:
      '「智能中心」提供催办、卡点、齐套等只读建议，挂在现有单据上。不自动改状态、不自动入库出库、不回写库管王。首页待办也可快速跳原单处理。',
    path: '/agents/center',
    pathLabel: '打开智能中心',
  },
  {
    id: 'goods',
    keywords: ['库存', '货品', '查库存', '结存'],
    title: '怎么查库存？',
    answer:
      '「仓储 → 货品库存」查看结存。客户料入库后在对应客户库；成品相关仓另有 PCBA半成品仓 / 整机成品仓 等入口。',
    path: '/master/goods',
    pathLabel: '打开货品库存',
  },
  {
    id: 'password',
    keywords: ['改密码', '密码', '登录', '退出'],
    title: '改密码 / 退出？',
    answer:
      '右上角可退出登录。首次登录若要求改密，会进入修改密码页；日常也可走系统账号相关入口（管理员维护账号权限）。',
  },
  {
    id: 'menu',
    keywords: ['菜单', '在哪', '入口', '怎么进', '导航'],
    title: '菜单怎么找功能？',
    answer:
      '左侧一级图标栏选模块（销售/PMC/生产/仓储/资料等），二级面板点具体页面。顶栏多标签可切换已开页面。权限不足的菜单不会显示。',
  },
  {
    id: 'flow',
    keywords: ['全流程', '主链', '端到端', '一张单', '从头到尾', '怎么跑通'],
    title: '一张销售订单全流程怎么走？',
    answer:
      '顺序：销售建单并确认 → PMC 跑 MRP、确认计划、下推 →（有采购则采购确认→来料判定→入库）→ 加工单下达并生成领料草稿 → 仓管确认发料 → 品质判定 → 成品入库过账 → 销售出库过账 → 发货确认 → 财务核销关账。智能中心只催办，关键节点必须人工点确认/审核。可再问「扫码入库」「领料」「发货」等细步骤。',
    path: '/agents/center',
    pathLabel: '打开智能中心',
  },
  {
    id: 'owner',
    keywords: ['货主', '客供', '客户料', '分货主', 'internal'],
    title: '货主 / 客供料怎么理解？',
    answer:
      '货主 internal 是自购料；货主=客户代码是该客户客供/专料。入库先锁客户，查库存看分货主。客供料不能当自购可用。',
    path: '/master/goods',
    pathLabel: '打开货品库存',
  },
  {
    id: 'finance',
    keywords: ['财务', '对账', '核销', '关账', '应收'],
    title: '财务对账关账怎么做？',
    answer:
      '「财务 → 财务核算对账」：输入销售单号 → 一键收款核销 → 对账关账。发货未确认不要关账；系统不会自动关账。',
    path: '/finance/so-recon',
    pathLabel: '打开财务对账',
  },
  {
    id: 'qa',
    keywords: ['品质', '检验', '判定', 'QA', '来料', '合格'],
    title: '品质检验在哪判定？',
    answer:
      '「品质」：采购来料检验、生产检验、委外来料检验。加工单建 QA 后到生产检验人工判定；智能体只催办，不自动写合格/不合格。',
    path: '/production/qa',
    pathLabel: '打开生产检验',
  },
]

const QUICK_CHIPS = [
  '扫码入库怎么做？',
  '审核反审核怎么用？',
  '一张订单全流程怎么走？',
  '发货出库怎么走？',
  '怎么查库存？',
]

export function quickChips(): string[] {
  return [...QUICK_CHIPS]
}

/** 寒暄 / 自我介绍等基础对话（优先于手册检索） */
function matchBasicChat(q: string): string | null {
  const t = q.trim().replace(/[！!。.…～~]+$/g, '')
  if (!t) return null

  // 纯问候
  if (/^(你好|您好|嗨|哈喽|hello|hi|hey|早上好|早安|上午好|中午好|下午好|晚上好|晚安)(啊|呀|哇|呢|嘛)?$/i.test(t)) {
    return '你好！我是景立创智能助手，可以问系统怎么操作。例如：扫码入库、审核反审、全流程、领料、发货、查库存。也可点下方快捷问题。'
  }
  // 带问候的短句
  if (/^(你好|您好)[,，\s]*(在吗|吗)?$/i.test(t) || /^(在吗|有人吗|在不在)$/i.test(t)) {
    return '在的。我是景立创智能助手，专门解答本系统操作问题。想问哪一步？比如扫码入库、领料确认、发货出库。'
  }
  if (/你是谁|你叫什么|你叫啥|自我介绍|介绍一下你|你是什么/.test(t)) {
    return '我是「景立创智能助手」，挂在 EMS 里帮你查操作步骤。已加载《系统操作手册》。我不会自动过账、不会改库存，关键确认仍须人工在原页完成。'
  }
  if (/你能做什么|可以问什么|怎么用你|你会什么|有什么功能|帮助|帮帮我|^help$|^\?$|^？$/.test(t)) {
    return '你可以问：菜单入口、扫码入库、审核/反审、BOM、齐套、领料、加工单、品质判定、成品入库、发货出库、财务关账，以及「一张订单全流程」。点下方快捷问题最快。'
  }
  if (/^(谢谢|谢谢你|多谢|感谢|thanks|thank you|辛苦了)(了|啦|啊|呀)?$/i.test(t)) {
    return '不客气。还有操作问题随时再问我。'
  }
  if (/^(再见|拜拜|bye|下次见|先这样)(了|啦|啊)?$/i.test(t)) {
    return '好的，再见。需要时再点我问操作。'
  }
  if (/^(好的|好|嗯|哦|知道了|明白了|收到|ok|okay)$/i.test(t)) {
    return '好。若要继续，可问具体步骤，或点下方快捷问题。'
  }
  return null
}

function scoreEntry(q: string, entry: FaqEntry): number {
  const text = q.toLowerCase()
  let score = 0
  for (const kw of entry.keywords) {
    const k = kw.toLowerCase()
    if (text.includes(k)) score += k.length >= 4 ? 3 : 2
  }
  if (text.includes(entry.title.replace(/[？?]/g, '').toLowerCase().slice(0, 4))) score += 1
  if (/全流程|端到端|主链|一张单|从头到尾/.test(text) && entry.id === 'flow') score += 8
  return score
}

function asFaq(chunk: KbChunk): FaqEntry {
  return {
    id: chunk.id,
    keywords: chunk.keywords,
    title: chunk.title,
    answer: chunk.answer,
    path: chunk.path,
    pathLabel: chunk.pathLabel,
  }
}

export function answerQuestion(question: string): {
  answer: string
  hit?: FaqEntry
  suggestions: FaqEntry[]
} {
  const q = question.trim()
  if (!q) {
    return {
      answer: '请输入要问的操作，例如「扫码入库怎么做」「全流程怎么走」。',
      suggestions: FAQ_ENTRIES.slice(0, 4),
    }
  }

  const basic = matchBasicChat(q)
  if (basic) {
    return {
      answer: basic,
      suggestions: FAQ_ENTRIES.filter((e) =>
        ['scan-inbound', 'audit', 'flow', 'shipping', 'goods'].includes(e.id),
      ),
    }
  }

  const faqRanked = FAQ_ENTRIES.map((e) => ({ e, s: scoreEntry(q, e) }))
    .filter((x) => x.s > 0)
    .sort((a, b) => b.s - a.s)

  const kbRanked = searchHandbook(q)

  const bestFaq = faqRanked[0]
  const bestKb = kbRanked[0]

  // 短 FAQ 命中够强时优先（对话更短）；否则用手册段落（更细）
  const useKb =
    !!bestKb && (!bestFaq || bestKb.score > bestFaq.s || (bestFaq.s < 4 && bestKb.score >= 3))

  const hit: FaqEntry | undefined = useKb
    ? asFaq(bestKb.chunk)
    : bestFaq
      ? bestFaq.e
      : undefined

  const suggestions: FaqEntry[] = []
  const seen = new Set<string>()
  const push = (e: FaqEntry) => {
    if (seen.has(e.id) || (hit && e.id === hit.id)) return
    seen.add(e.id)
    suggestions.push(e)
  }
  for (const x of faqRanked.slice(0, 4)) push(x.e)
  for (const x of kbRanked.slice(0, 4)) push(asFaq(x.chunk))
  if (!suggestions.length) {
    for (const e of FAQ_ENTRIES.slice(0, 5)) push(e)
  }

  if (!hit) {
    return {
      answer: `暂时没匹配到具体说明（知识库已载入手册约 ${HANDBOOK_CHUNKS.length} 节）。可试：扫码入库、审核反审、全流程、领料、发货、齐套、财务关账。或点下方快捷问题。`,
      suggestions: suggestions.slice(0, 5),
    }
  }

  const prefix = useKb ? '【操作手册】' : ''
  return {
    answer: prefix ? `${prefix}${hit.answer}` : hit.answer,
    hit,
    suggestions: suggestions.slice(0, 4),
  }
}

/** 供调试 / 状态展示：手册已载入节数 */
export function handbookSectionCount(): number {
  return HANDBOOK_CHUNKS.length
}
