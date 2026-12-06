/** 维修台：不良现象 / 修复方式词库（按站） */

export const DEFECT_VOCAB_SMT = [
  '连锡',
  '少锡',
  '空焊',
  '假焊',
  '偏位',
  '侧立',
  '立碑',
  '少料',
  '反向',
  '漏印',
  '反白',
  '浮高',
  '撞件',
  '反贴',
  '错料',
  '翘角',
  '飞料',
  '不溶锡',
  '锡珠',
  '破损',
  '多件',
] as const

export const DEFECT_VOCAB_DIP = [
  '少件',
  '错件',
  '反向',
  '短路',
  '空焊',
  '少锡',
  '浮高（不出脚）',
  '气孔',
  '偏移',
  '跪脚',
  '撞件',
  '包锡',
  '冷焊',
  '锡洞',
] as const

/** 单板功能维修（ATE / ICT / 老化等） */
export const DEFECT_VOCAB_TEST = [
  'ATE测试不良',
  'ICT测试不良',
  '功能不良',
  '不开机',
  '电流异常',
  '通讯不良',
  '电压异常',
  '程序异常',
  '接口不良',
  '元件损坏',
  '虚焊/连锡',
  '错料/少料',
  '短路',
  '开路',
  '复测合格',
] as const

/** QA / 整机段 */
export const DEFECT_VOCAB_QA = [
  '三防漆不良',
  '少料/少件/少条码',
  '浮高（不出脚）',
  '歪斜',
  '飞料（飞脚）',
  '反向',
  '错件',
  '撞件/损件',
  '焊点不良',
  '锡堵孔',
  '短路/连锡',
  '锡渣/锡珠',
  '残留零件脚/防焊胶/锡珠',
  '五金/安装孔上锡',
  '偏位/少锡',
  '变形',
  '跪脚/弯脚/漏弯脚',
  '跳帽',
  '未分板边/未撕胶纸',
  '漏螺丝/未打紧/螺丝堵孔',
  '漏剪脚/漏刷三防',
  '漏点胶/点/灌胶不良',
  '漏打白胶/白胶不够',
  '漏测试/漏盖章/漏标签/条码',
  '脏污/异物/残留不良标',
  '插针歪斜/掉针',
  '插座损坏/端子破裂',
  '条码损坏/贴错/小白损坏',
  '移位/偏位',
  'MOS管螺丝未锁紧',
  '不透锡',
] as const

export const REPAIR_ACTION_VOCAB = [
  '补焊',
  '更换',
  '重贴',
  '加锡',
  '去锡',
  '校正',
  '重装',
  '补料',
  '补点胶',
  '补刷三防',
  '补打螺丝',
  '补剪脚',
  '补标签',
  '清洁',
  '复测合格',
] as const

export type RepairVocabSegment = 'smt' | 'dip' | 'test' | 'assy' | 'qa' | ''

export function defectVocabForSegment(segment: RepairVocabSegment | string): string[] {
  const s = String(segment || '')
    .trim()
    .toLowerCase()
  if (s === 'smt') return [...DEFECT_VOCAB_SMT]
  if (s === 'dip') return [...DEFECT_VOCAB_DIP]
  if (
    s === 'test' ||
    s === '单板测试' ||
    s === '测试' ||
    s === '单板功能' ||
    s === '单板功能维修' ||
    s === 'board_func'
  )
    return [...DEFECT_VOCAB_TEST]
  if (s === 'assy' || s === 'qa' || s === '整机') return [...DEFECT_VOCAB_QA]
  // 未分站：合并去重，SMT 优先
  const seen = new Set<string>()
  const out: string[] = []
  for (const x of [
    ...DEFECT_VOCAB_SMT,
    ...DEFECT_VOCAB_DIP,
    ...DEFECT_VOCAB_TEST,
    ...DEFECT_VOCAB_QA,
  ]) {
    if (seen.has(x)) continue
    seen.add(x)
    out.push(x)
  }
  return out
}

const LS_DEFECT = 'ems_repair_defect_custom'
const LS_ACTION = 'ems_repair_action_custom'

function readCustom(key: string): string[] {
  try {
    const raw = localStorage.getItem(key)
    if (!raw) return []
    const arr = JSON.parse(raw)
    return Array.isArray(arr) ? arr.map((x) => String(x || '').trim()).filter(Boolean) : []
  } catch {
    return []
  }
}

function writeCustom(key: string, items: string[]) {
  try {
    const uniq: string[] = []
    const seen = new Set<string>()
    for (const x of items) {
      const t = String(x || '').trim()
      if (!t || seen.has(t)) continue
      seen.add(t)
      uniq.push(t)
      if (uniq.length >= 40) break
    }
    localStorage.setItem(key, JSON.stringify(uniq))
  } catch {
    /* ignore */
  }
}

export function mergeDefectOptions(segment: RepairVocabSegment | string, extras: string[] = []): string[] {
  const base = defectVocabForSegment(segment)
  const custom = readCustom(LS_DEFECT)
  const seen = new Set<string>()
  const out: string[] = []
  for (const x of [...extras, ...custom, ...base]) {
    const t = String(x || '').trim()
    if (!t || seen.has(t)) continue
    seen.add(t)
    out.push(t)
  }
  return out
}

export function mergeRepairActionOptions(extras: string[] = []): string[] {
  const base = [...REPAIR_ACTION_VOCAB]
  const custom = readCustom(LS_ACTION)
  const seen = new Set<string>()
  const out: string[] = []
  for (const x of [...extras, ...custom, ...base]) {
    const t = String(x || '').trim()
    if (!t || seen.has(t)) continue
    seen.add(t)
    out.push(t)
  }
  return out
}

export function rememberDefectCustom(values: string[]) {
  const base = new Set(defectVocabForSegment(''))
  const prev = readCustom(LS_DEFECT)
  const add = values.map((x) => String(x || '').trim()).filter((x) => x && !base.has(x))
  if (!add.length) return
  writeCustom(LS_DEFECT, [...add, ...prev])
}

export function rememberRepairActionCustom(values: string[]) {
  const base = new Set(REPAIR_ACTION_VOCAB)
  const prev = readCustom(LS_ACTION)
  const add = values.map((x) => String(x || '').trim()).filter((x) => x && !base.has(x))
  if (!add.length) return
  writeCustom(LS_ACTION, [...add, ...prev])
}

export function splitVocabValues(raw: string): string[] {
  return String(raw || '')
    .split(/[;；、,，|/]+/)
    .map((x) => x.trim())
    .filter(Boolean)
}

export function joinVocabValues(vals: string[]): string {
  return vals
    .map((x) => String(x || '').trim())
    .filter(Boolean)
    .join('；')
}
