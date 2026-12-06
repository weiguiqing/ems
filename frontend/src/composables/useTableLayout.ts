/**
 * 表格列序 / 列宽 / 显隐 / 左侧冻结：跟登录账号走（服务端），本机短缓存加速首屏。
 * 各列表传入独立 tableKey，互不覆盖。
 * 冻结入口：表头筛选小窗「冻结」（provide → EmsThMenu）。
 */
import { computed, onMounted, provide, reactive, ref, watch } from 'vue'
import { fetchUiPref, saveUiPref } from '@/api/uiPrefs'
import {
  EMS_TABLE_LAYOUT_FREEZE,
  type EmsTableLayoutFreezeApi,
} from '@/components/table/emsTableKeys'

export type TableLayoutState = {
  order: string[]
  groupOrder: Record<string, string[]>
  widths: Record<string, number>
  visible: Record<string, boolean>
  /** 左侧冻结列（跟账号）；仅连续前缀生效，与 el-table fixed 一致 */
  frozen: Record<string, boolean>
}

function mergeOrder(saved: unknown, defaults: string[]): string[] {
  const known = new Set(defaults)
  const out: string[] = []
  if (Array.isArray(saved)) {
    for (const k of saved) {
      if (typeof k === 'string' && known.has(k) && !out.includes(k)) out.push(k)
    }
  }
  // 缺省新增列按 defaults 相对位置插入（如涂覆后插 QA/包装），避免一律甩到末尾
  for (let i = 0; i < defaults.length; i++) {
    const k = defaults[i]
    if (out.includes(k)) continue
    let insertAt = out.length
    for (let j = i - 1; j >= 0; j--) {
      const idx = out.indexOf(defaults[j])
      if (idx >= 0) {
        insertAt = idx + 1
        break
      }
    }
    if (insertAt >= out.length) out.push(k)
    else out.splice(insertAt, 0, k)
  }
  return out
}

function mergeGroupOrder(
  saved: unknown,
  defaults: Record<string, string[]>,
): Record<string, string[]> {
  const out: Record<string, string[]> = {}
  const src = saved && typeof saved === 'object' ? (saved as Record<string, unknown>) : {}
  for (const [gk, defs] of Object.entries(defaults)) {
    out[gk] = mergeOrder(src[gk], defs)
  }
  return out
}

function mergeWidths(saved: unknown, defaults: Record<string, number>): Record<string, number> {
  const out: Record<string, number> = { ...defaults }
  if (!saved || typeof saved !== 'object') return out
  for (const [k, v] of Object.entries(saved as Record<string, unknown>)) {
    const n = Number(v)
    if (Number.isFinite(n) && n >= 48 && n <= 800) out[k] = Math.round(n)
  }
  return out
}

function mergeVisible(
  saved: unknown,
  defaults: Record<string, boolean>,
): Record<string, boolean> {
  const out: Record<string, boolean> = { ...defaults }
  if (!saved || typeof saved !== 'object') return out
  for (const [k, v] of Object.entries(saved as Record<string, unknown>)) {
    // 仅合并已知列；忽略历史脏键，避免无限膨胀
    if (k in defaults && typeof v === 'boolean') out[k] = v
  }
  return out
}

function mergeFrozen(
  saved: unknown,
  defaults: Record<string, boolean>,
  knownKeys: Set<string>,
): Record<string, boolean> {
  const out: Record<string, boolean> = { ...defaults }
  if (!saved || typeof saved !== 'object') return out
  for (const [k, v] of Object.entries(saved as Record<string, unknown>)) {
    if (!knownKeys.has(k) || typeof v !== 'boolean') continue
    out[k] = v
  }
  return out
}

function buildDefaultFrozen(
  knownKeys: string[],
  override?: Record<string, boolean>,
): Record<string, boolean> {
  const out: Record<string, boolean> = {}
  for (const k of knownKeys) {
    if (!k) continue
    out[k] = override?.[k] === true
  }
  if (override) {
    for (const [k, v] of Object.entries(override)) {
      if (typeof v === 'boolean') out[k] = v
    }
  }
  return out
}

/**
 * 默认显隐：主列 + 分组子列 + 有默认宽度的列全部纳入。
 * 否则分组子列（如订单进度「烧录」）保存 false 后 merge 会被丢掉，再开仍勾选。
 */
function buildDefaultVisible(
  order: string[],
  groupOrder: Record<string, string[]>,
  widths: Record<string, number>,
  override?: Record<string, boolean>,
): Record<string, boolean> {
  const out: Record<string, boolean> = {}
  const add = (key: string) => {
    const k = (key || '').trim()
    if (!k || k in out) return
    out[k] = override?.[k] !== false
  }
  for (const k of order) add(k)
  for (const keys of Object.values(groupOrder || {})) {
    for (const k of keys || []) add(k)
  }
  for (const k of Object.keys(widths || {})) add(k)
  if (override) {
    for (const [k, v] of Object.entries(override)) {
      if (typeof v === 'boolean') out[k] = v
    }
  }
  return out
}

function cacheKey(tableKey: string) {
  return `ems_table_layout:${tableKey}`
}

function readLocal(tableKey: string): Partial<TableLayoutState> | null {
  try {
    const raw = localStorage.getItem(cacheKey(tableKey))
    if (!raw) return null
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? parsed : null
  } catch {
    return null
  }
}

function writeLocal(tableKey: string, state: TableLayoutState) {
  try {
    localStorage.setItem(cacheKey(tableKey), JSON.stringify(state))
  } catch {
    /* ignore quota */
  }
}

/** 有实质列偏好才算有效；空 {} 不得覆盖本机已保存布局 */
function hasLayoutData(payload: unknown): boolean {
  if (!payload || typeof payload !== 'object') return false
  const p = payload as Record<string, unknown>
  if (Array.isArray(p.order) && p.order.length > 0) return true
  if (p.visible && typeof p.visible === 'object' && Object.keys(p.visible as object).length > 0) {
    return true
  }
  if (p.widths && typeof p.widths === 'object' && Object.keys(p.widths as object).length > 0) {
    return true
  }
  if (p.frozen && typeof p.frozen === 'object' && Object.keys(p.frozen as object).length > 0) {
    return true
  }
  if (
    p.groupOrder &&
    typeof p.groupOrder === 'object' &&
    Object.values(p.groupOrder as Record<string, unknown>).some(
      (v) => Array.isArray(v) && v.length > 0,
    )
  ) {
    return true
  }
  return false
}

/** 可拉伸列：宽屏用 min-width 吃掉右侧空白；短列仍固定 width */
const FLEX_KEY_RE =
  /(name|spec|remark|customer|material|goods|product|title|desc|address|model_code|purchase_no|so_no|mo_no|bom_no|partner|supplier|external_po|pcba|company|subject|content|memo|note|hint|line_no|line_name|doc_no|po_no|ww_no|voucher_no|stocktake_no|summary|message|rel_path|owner|operator|source_label|lines_summary|lines_preview|warehouse_code|from_owner|to_owner|username|display_name|position|last_op)/i
const FIXED_KEY_RE =
  /(qty|amount|status|date|rate|price|count|unit|tax|kind|seq|^id$|is_active|active|type$|_at$|ops|action)/i

function inferFlexKeys(order: string[]): Set<string> {
  const out = new Set<string>()
  for (const k of order) {
    if (!k) continue
    if (FIXED_KEY_RE.test(k) && !/(name|spec|remark|customer)/i.test(k)) continue
    if (FLEX_KEY_RE.test(k)) out.add(k)
  }
  return out
}

export function useTableLayout(options: {
  tableKey: string
  defaultOrder: string[]
  defaultGroupOrder?: Record<string, string[]>
  defaultWidths: Record<string, number>
  /** 缺省全部显示；可传部分 false */
  defaultVisible?: Record<string, boolean>
  /** 缺省左侧冻结列（true）；未传则全不冻 */
  defaultFrozen?: Record<string, boolean>
  /** 表头 prop → 布局列 key（如 pmc_released_at → purchase_date） */
  freezeKeyByProp?: Record<string, string>
  /** 表头列标题 → 布局列 key */
  freezeKeyByLabel?: Record<string, string>
  /** 是否向表头小窗 provide 冻结能力；默认 true */
  headerFreeze?: boolean
  /**
   * 可拉伸列（用 min-width）。不传则按列名启发式推断。
   * 传空数组 = 关闭自动推断（全部固定 width）。
   */
  flexKeys?: string[]
  /**
   * 旧版 tableKey（如 bump 版本后）。本机/服务端当前键无内容时，按顺序回填并迁到新键。
   */
  legacyTableKeys?: string[]
}) {
  const { tableKey, defaultOrder, defaultWidths } = options
  const defaultGroupOrder = options.defaultGroupOrder || {}
  const legacyTableKeys = (options.legacyTableKeys || []).filter(
    (k) => typeof k === 'string' && k.trim() && k !== tableKey,
  )
  const defaultVisible = buildDefaultVisible(
    defaultOrder,
    defaultGroupOrder,
    defaultWidths,
    options.defaultVisible,
  )
  const knownLeafKeys = (() => {
    const keys = new Set<string>()
    for (const k of defaultOrder) {
      if (k && !(k in defaultGroupOrder)) keys.add(k)
    }
    for (const arr of Object.values(defaultGroupOrder)) {
      for (const k of arr || []) if (k) keys.add(k)
    }
    for (const k of Object.keys(defaultWidths)) if (k) keys.add(k)
    for (const k of Object.keys(defaultVisible)) if (k) keys.add(k)
    return keys
  })()
  /** 可冻结的主列（不含 material/process 等分组壳与子列） */
  const mainFreezeKeys = new Set(
    defaultOrder.filter((k) => k && !(k in defaultGroupOrder)),
  )
  const freezeKeyByProp = options.freezeKeyByProp || {}
  const freezeKeyByLabel = options.freezeKeyByLabel || {}
  const defaultFrozen = buildDefaultFrozen([...knownLeafKeys], options.defaultFrozen)
  const flexKeySet =
    options.flexKeys !== undefined
      ? new Set(options.flexKeys)
      : inferFlexKeys(defaultOrder)

  const order = ref<string[]>([...defaultOrder])
  const groupOrder = reactive<Record<string, string[]>>(
    Object.fromEntries(Object.entries(defaultGroupOrder).map(([k, v]) => [k, [...v]])),
  )
  const widths = reactive<Record<string, number>>({ ...defaultWidths })
  const visible = reactive<Record<string, boolean>>({ ...defaultVisible })
  const frozen = reactive<Record<string, boolean>>({ ...defaultFrozen })
  const ready = ref(false)
  const dragKey = ref('')
  let saveTimer: number | null = null
  let saving = false
  let pendingFlush = false
  let resizing: { key: string; startX: number; startW: number } | null = null

  function snapshot(): TableLayoutState {
    return {
      order: [...order.value],
      groupOrder: Object.fromEntries(Object.entries(groupOrder).map(([k, v]) => [k, [...v]])),
      widths: { ...widths },
      visible: { ...visible },
      frozen: { ...frozen },
    }
  }

  function applyPayload(payload: Record<string, unknown> | null | undefined) {
    const p = payload || {}
    order.value = mergeOrder(p.order, defaultOrder)
    const g = mergeGroupOrder(p.groupOrder, defaultGroupOrder)
    for (const k of Object.keys(groupOrder)) delete groupOrder[k]
    Object.assign(groupOrder, g)
    const w = mergeWidths(p.widths, defaultWidths)
    for (const k of Object.keys(widths)) delete widths[k]
    Object.assign(widths, w)
    const vis = mergeVisible(p.visible, defaultVisible)
    for (const k of Object.keys(visible)) delete visible[k]
    Object.assign(visible, vis)
    // 旧偏好无 frozen 字段时保留默认冻结，避免 bump 后左侧全散
    if (p.frozen && typeof p.frozen === 'object') {
      const fr = mergeFrozen(p.frozen, defaultFrozen, knownLeafKeys)
      for (const k of Object.keys(frozen)) delete frozen[k]
      Object.assign(frozen, fr)
    }
  }

  async function persistToServer(snap: TableLayoutState) {
    try {
      await saveUiPref(`table:${tableKey}`, snap)
      return true
    } catch {
      try {
        await saveUiPref(`table:${tableKey}`, snap)
        return true
      } catch {
        return false
      }
    }
  }

  async function flushSave() {
    if (saving) {
      pendingFlush = true
      return
    }
    saving = true
    try {
      do {
        pendingFlush = false
        const snap = snapshot()
        writeLocal(tableKey, snap)
        await persistToServer(snap)
      } while (pendingFlush)
    } finally {
      saving = false
    }
  }

  /** 拖宽等高频操作：本机立刻写，服务端短防抖；列设置确定走 flushSave */
  function scheduleSave() {
    writeLocal(tableKey, snapshot())
    if (saveTimer != null) window.clearTimeout(saveTimer)
    saveTimer = window.setTimeout(() => {
      saveTimer = null
      void flushSave()
    }, 450)
  }

  function saveNow() {
    if (saveTimer != null) {
      window.clearTimeout(saveTimer)
      saveTimer = null
    }
    void flushSave()
  }

  function colWidth(key: string, fallback: number) {
    const n = Number(widths[key])
    return Number.isFinite(n) && n >= 48 ? n : fallback
  }

  function isFlexCol(key: string) {
    return flexKeySet.has(key)
  }

  /** 给 el-table-column：可拉列 → minWidth，短列 → width */
  function colSizeProps(key: string, fallback: number): { width?: number; minWidth?: number } {
    const w = colWidth(key, fallback)
    if (isFlexCol(key)) return { minWidth: w }
    return { width: w }
  }

  function isColVisible(key: string) {
    return visible[key] !== false
  }

  function isColFrozen(key: string) {
    return frozen[key] === true
  }

  /**
   * el-table 左侧冻结：仅「可见主列顺序」里从左起连续勾选冻结的列生效。
   * 分组壳（material/process）本身不冻；其子列冻结需业务侧单独绑 :fixed。
   */
  function colFixed(key: string): 'left' | undefined {
    if (!key || frozen[key] !== true || visible[key] === false) return undefined
    for (const k of order.value) {
      if (k in defaultGroupOrder) continue
      if (visible[k] === false) continue
      if (k === key) return 'left'
      if (frozen[k] !== true) return undefined
    }
    return undefined
  }

  function mainVisibleLeafKeys(): string[] {
    return order.value.filter(
      (k) => mainFreezeKeys.has(k) && visible[k] !== false,
    )
  }

  function resolveFreezeKey(prop: string, label?: string): string | null {
    const p = String(prop || '').trim()
    const lb = String(label || '').trim()
    const mapped = (p && freezeKeyByProp[p]) || p
    if (mapped && mainFreezeKeys.has(mapped)) return mapped
    if (lb && freezeKeyByLabel[lb] && mainFreezeKeys.has(freezeKeyByLabel[lb])) {
      return freezeKeyByLabel[lb]
    }
    return null
  }

  function freezeUpTo(key: string): boolean {
    const leafs = mainVisibleLeafKeys()
    const idx = leafs.indexOf(key)
    if (idx < 0) return false
    for (const k of Object.keys(frozen)) frozen[k] = false
    for (let i = 0; i <= idx; i++) frozen[leafs[i]] = true
    saveNow()
    return true
  }

  function unfreezeAll() {
    let any = false
    for (const k of Object.keys(frozen)) {
      if (frozen[k]) any = true
      frozen[k] = false
    }
    if (any) saveNow()
  }

  function hasFrozen() {
    return Object.values(frozen).some((v) => v === true)
  }

  function isFrozenBoundary(key: string) {
    const leafs = mainVisibleLeafKeys()
    let last = ''
    for (const k of leafs) {
      if (frozen[k] === true) last = k
      else break
    }
    return !!last && last === key
  }

  if (options.headerFreeze !== false) {
    const api: EmsTableLayoutFreezeApi = {
      resolveKey: resolveFreezeKey,
      freezeUpTo,
      unfreezeAll,
      hasFrozen,
      isFrozenBoundary,
    }
    provide(EMS_TABLE_LAYOUT_FREEZE, api)
  }

  function setColVisible(key: string, on: boolean) {
    if (!(key in defaultVisible)) return
    if (!on) {
      const shown = order.value.filter((k) => visible[k] !== false)
      if (shown.length <= 1 && shown[0] === key) return
    }
    visible[key] = on
    scheduleSave()
  }

  function onHeaderDragStart(key: string, e: DragEvent) {
    dragKey.value = key
    e.dataTransfer?.setData('text/plain', key)
    if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move'
  }

  function onHeaderDrop(targetKey: string, list: 'order' | string = 'order') {
    const fromKey = dragKey.value
    dragKey.value = ''
    if (!fromKey || fromKey === targetKey) return
    if (list === 'order') {
      const from = order.value.indexOf(fromKey)
      const to = order.value.indexOf(targetKey)
      if (from < 0 || to < 0) return
      const next = order.value.slice()
      const [item] = next.splice(from, 1)
      next.splice(to, 0, item)
      order.value = next
    } else {
      const arr = groupOrder[list]
      if (!arr) return
      const from = arr.indexOf(fromKey)
      const to = arr.indexOf(targetKey)
      if (from < 0 || to < 0) return
      const next = arr.slice()
      const [item] = next.splice(from, 1)
      next.splice(to, 0, item)
      groupOrder[list] = next
    }
    scheduleSave()
  }

  function setColWidth(key: string, width: number) {
    if (!(key in defaultWidths) && !(key in widths)) return
    const n = Math.round(Number(width))
    if (!Number.isFinite(n)) return
    widths[key] = Math.min(800, Math.max(48, n))
    scheduleSave()
  }

  function startResize(key: string, e: MouseEvent) {
    e.preventDefault()
    e.stopPropagation()
    const startW = colWidth(key, defaultWidths[key] || 100)
    resizing = { key, startX: e.clientX, startW }
    const onMove = (ev: MouseEvent) => {
      if (!resizing) return
      const next = Math.min(800, Math.max(48, resizing.startW + (ev.clientX - resizing.startX)))
      widths[resizing.key] = next
    }
    const onUp = () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
      if (resizing) {
        resizing = null
        scheduleSave()
      }
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }

  function resetLayout() {
    order.value = [...defaultOrder]
    for (const k of Object.keys(groupOrder)) delete groupOrder[k]
    Object.assign(
      groupOrder,
      Object.fromEntries(Object.entries(defaultGroupOrder).map(([k, v]) => [k, [...v]])),
    )
    for (const k of Object.keys(widths)) delete widths[k]
    Object.assign(widths, { ...defaultWidths })
    for (const k of Object.keys(visible)) delete visible[k]
    Object.assign(visible, { ...defaultVisible })
    for (const k of Object.keys(frozen)) delete frozen[k]
    Object.assign(frozen, { ...defaultFrozen })
    saveNow()
  }

  function applyLayout(next: Partial<TableLayoutState>) {
    if (Array.isArray(next.order)) order.value = mergeOrder(next.order, defaultOrder)
    if (next.groupOrder) {
      const g = mergeGroupOrder(next.groupOrder, defaultGroupOrder)
      for (const k of Object.keys(groupOrder)) delete groupOrder[k]
      Object.assign(groupOrder, g)
    }
    if (next.widths) {
      const w = mergeWidths(next.widths, defaultWidths)
      for (const k of Object.keys(widths)) delete widths[k]
      Object.assign(widths, w)
    }
    if (next.visible) {
      const vis = mergeVisible(next.visible, defaultVisible)
      for (const k of Object.keys(visible)) delete visible[k]
      Object.assign(visible, vis)
    }
    if (next.frozen) {
      const fr = mergeFrozen(next.frozen, defaultFrozen, knownLeafKeys)
      for (const k of Object.keys(frozen)) delete frozen[k]
      Object.assign(frozen, fr)
    }
    // 列设置弹窗「确定」：立刻本机+服务端双写，避免刷新落在防抖窗口内丢偏好
    saveNow()
  }

  const layoutHint = computed(
    () => '可调列显隐、顺序与宽度；左侧冻结在表头筛选小窗操作。偏好跟账号保存。',
  )

  onMounted(async () => {
    // 1) 本机当前键 → 旧键回填（首屏先出记忆，避免闪默认列）
    const local = readLocal(tableKey)
    const hadLocal = hasLayoutData(local)
    let seededFromLegacyLocal = false
    if (hadLocal) {
      applyPayload(local as Record<string, unknown>)
    } else {
      for (const legacy of legacyTableKeys) {
        const leg = readLocal(legacy)
        if (!hasLayoutData(leg)) continue
        applyPayload(leg as Record<string, unknown>)
        writeLocal(tableKey, snapshot())
        seededFromLegacyLocal = true
        break
      }
    }

    // 仅在「本机/旧键确有偏好」或「从旧服务端迁来」时回写，避免把纯默认灌进账号
    let needHealServer = hadLocal || seededFromLegacyLocal
    try {
      // 2) 服务端当前键：有内容才覆盖；空 {} 绝不能冲掉本机
      const res = await fetchUiPref(`table:${tableKey}`)
      if (hasLayoutData(res.payload)) {
        applyPayload(res.payload as Record<string, unknown>)
        writeLocal(tableKey, snapshot())
        needHealServer = false
      } else {
        // 3) 当前键空 → 试旧键服务端，迁到新键
        for (const legacy of legacyTableKeys) {
          try {
            const old = await fetchUiPref(`table:${legacy}`)
            if (!hasLayoutData(old.payload)) continue
            applyPayload(old.payload as Record<string, unknown>)
            writeLocal(tableKey, snapshot())
            needHealServer = true
            break
          } catch {
            /* 继续试下一旧键 */
          }
        }
      }
    } catch {
      /* 离线：保留本机/旧键布局 */
    } finally {
      ready.value = true
    }

    if (needHealServer) {
      void flushSave()
    }
  })

  watch(
    () => [
      order.value.join('|'),
      JSON.stringify(groupOrder),
      JSON.stringify(widths),
      JSON.stringify(visible),
      JSON.stringify(frozen),
    ],
    () => {
      if (!ready.value) return
      writeLocal(tableKey, snapshot())
    },
  )

  return {
    ready,
    order,
    groupOrder,
    widths,
    visible,
    frozen,
    dragKey,
    colWidth,
    colSizeProps,
    colFixed,
    freezeUpTo,
    unfreezeAll,
    resolveFreezeKey,
    isFlexCol,
    isColVisible,
    isColFrozen,
    setColVisible,
    onHeaderDragStart,
    onHeaderDrop,
    startResize,
    setColWidth,
    resetLayout,
    applyLayout,
    scheduleSave,
    layoutHint,
  }
}
