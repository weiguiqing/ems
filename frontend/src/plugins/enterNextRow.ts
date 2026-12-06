/**
 * 全系统：表格行内输入按 Enter → 焦点落到下一行同列（同序）可编辑输入。
 *
 * 范围：.el-table__body / 普通 table tbody 内的 text/number 输入
 * 排除：下拉、日期、多行文本、disabled/readonly、扫码类、显式关闭
 * 关闭：input 或祖先加 data-ems-enter-next="off" / class="ems-enter-next-off"
 */
import type { App } from 'vue'

const SKIP_INPUT_TYPES = new Set([
  'checkbox',
  'radio',
  'button',
  'submit',
  'reset',
  'file',
  'hidden',
  'color',
  'range',
  'image',
])

function isOff(el: Element | null): boolean {
  if (!el) return false
  if (el.classList?.contains('ems-enter-next-off')) return true
  const v = el.getAttribute?.('data-ems-enter-next')
  if (v == null) return false
  const s = String(v).trim().toLowerCase()
  return s === 'off' || s === 'false' || s === '0' || s === 'no'
}

function isEditableRowInput(el: Element): el is HTMLInputElement {
  if (!(el instanceof HTMLInputElement)) return false
  if (el.disabled || el.readOnly) return false
  const type = (el.type || 'text').toLowerCase()
  if (SKIP_INPUT_TYPES.has(type)) return false
  if (el.closest('textarea')) return false
  if (el.closest('.el-select, .el-autocomplete, .el-cascader, .el-date-editor, .el-time-picker')) {
    return false
  }
  // 扫码主输入：不抢 Enter
  if (el.closest('.scan-code-input, .scan-input, [data-ems-scan]')) return false
  if (isOff(el) || isOff(el.closest('[data-ems-enter-next], .ems-enter-next-off'))) return false
  return true
}

function findDataRow(el: Element): HTMLTableRowElement | null {
  const row = el.closest('tr')
  if (!row) return null
  // Element Plus 表体 / 原生 tbody
  if (!row.closest('.el-table__body tbody, table tbody')) return null
  // 展开明细行等无标准单元格结构时仍尝试，但需有 input
  return row as HTMLTableRowElement
}

function rowEditableInputs(row: HTMLElement): HTMLInputElement[] {
  return Array.from(row.querySelectorAll('input')).filter(isEditableRowInput)
}

function nextDataRow(row: HTMLTableRowElement): HTMLTableRowElement | null {
  let cur: Element | null = row.nextElementSibling
  while (cur) {
    if (cur instanceof HTMLTableRowElement) {
      // 跳过空壳 / 无输入的展开行：继续找下一个有可编辑输入的行
      if (rowEditableInputs(cur).length) return cur
    }
    cur = cur.nextElementSibling
  }
  return null
}

function focusInput(input: HTMLInputElement) {
  try {
    input.focus({ preventScroll: false })
    // number/text 选中便于直接改
    if (typeof input.select === 'function') input.select()
  } catch {
    /* ignore */
  }
}

function onKeyDown(ev: KeyboardEvent) {
  if (ev.key !== 'Enter' || ev.shiftKey || ev.ctrlKey || ev.altKey || ev.metaKey) return
  if (ev.isComposing) return
  const target = ev.target
  if (!(target instanceof HTMLInputElement)) return
  if (!isEditableRowInput(target)) return

  const row = findDataRow(target)
  if (!row) return

  const inputs = rowEditableInputs(row)
  const idx = inputs.indexOf(target)
  if (idx < 0) return

  const nextRow = nextDataRow(row)
  if (!nextRow) return
  const nextInputs = rowEditableInputs(nextRow)
  const next = nextInputs[idx] || nextInputs[0]
  if (!next || next === target) return

  // 先让当前格失焦（触发 blur/@change 保存），再跳下一行
  ev.preventDefault()
  ev.stopPropagation()
  try {
    target.blur()
  } catch {
    /* ignore */
  }
  requestAnimationFrame(() => {
    focusInput(next)
  })
}

let installed = false

export function installEnterNextRow(_app?: App) {
  if (installed || typeof document === 'undefined') return
  installed = true
  document.addEventListener('keydown', onKeyDown, true)
}
