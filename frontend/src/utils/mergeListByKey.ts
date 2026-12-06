/**
 * 是否走静默刷新：已有数据且调用方声明 quiet 时，不转圈、合并行。
 */
export function isQuietReload(opts?: { quiet?: boolean }, hasRows = false): boolean {
  return !!opts?.quiet && !!hasRows
}

/**
 * 静默刷新按主键合并：尽量复用旧行对象，避免表格勾选/展开被整表替换冲掉。
 * - 旧行仍在新列表：Object.assign 到原对象后返回原引用
 * - 新增行：用新对象
 * - 已删行：自然丢掉（不保留幽灵勾选）
 */
export function mergeListByKey<T extends object>(
  prev: T[],
  next: T[],
  keyOf: (row: T) => string | number | null | undefined,
  patch?: (prevRow: T, nextRow: T) => void,
): T[] {
  if (!Array.isArray(next)) return []
  if (!prev?.length) return next.slice()

  const oldMap = new Map<string, T>()
  for (const row of prev) {
    const k = String(keyOf(row) ?? '').trim()
    if (k) oldMap.set(k, row)
  }

  return next.map((n) => {
    const k = String(keyOf(n) ?? '').trim()
    const old = k ? oldMap.get(k) : undefined
    if (!old) return n
    if (patch) {
      patch(old, n)
      return old
    }
    Object.assign(old as object, n)
    return old
  })
}

/** 焦点在输入框 / 下拉搜索时，视为正在编辑，自动刷新应让路 */
export function isEditingField(): boolean {
  if (typeof document === 'undefined') return false
  const el = document.activeElement as HTMLElement | null
  if (!el) return false
  const tag = (el.tagName || '').toUpperCase()
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  if (el.isContentEditable) return true
  return !!el.closest('.el-select__input, .el-input__inner, .el-textarea__inner')
}
