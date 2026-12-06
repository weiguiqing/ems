import { lockMcKittingSo, type McKittingItem, type McKittingResult } from '@/api/planning'

export type BatchKitPriorityRow = {
  so_id: number
  so_no: string
  line_id: number
  material_code: string
  material_name: string
  qty: number
  due_date: string
  shortage_count: number
  locked: boolean
}

function isItemLocked(it: McKittingItem): boolean {
  const st = String(it.material_lock_status || '').trim().toLowerCase()
  return st === 'posted' || st === 'locked' || Boolean(it.material_lock_id)
}

/** 从运算结果提取可调顺序的成品行（按结果原序；已锁排后并标记） */
export function buildBatchPriorityRows(result: McKittingResult | null | undefined): BatchKitPriorityRow[] {
  const items = result?.items || []
  const seen = new Set<number>()
  const unlocked: BatchKitPriorityRow[] = []
  const locked: BatchKitPriorityRow[] = []
  for (const it of items) {
    const lineId = Number(it.line_id || 0)
    const soId = Number(it.so_id || 0)
    if (!(lineId > 0) || !(soId > 0) || seen.has(lineId)) continue
    seen.add(lineId)
    const row: BatchKitPriorityRow = {
      so_id: soId,
      so_no: String(it.so_no || it.external_po_no || '').trim(),
      line_id: lineId,
      material_code: String(it.material_code || '').trim(),
      material_name: String(it.material_name || '').trim(),
      qty: Number(it.qty) || 0,
      due_date: String(it.due_date || '').trim(),
      shortage_count: Number(it.shortage_count) || 0,
      locked: isItemLocked(it),
    }
    if (row.locked) locked.push(row)
    else unlocked.push(row)
  }
  return [...unlocked, ...locked]
}

export type BatchLockProgress = {
  total: number
  done: number
  ok: number
  skip: number
  fail: number
  errors: string[]
}

/**
 * 按全局机型顺序逐行锁料（跨单共用料时，先锁的先占库）。
 * 已锁行跳过；同一销售单可多次按行追加锁。
 */
export async function lockBatchByPriority(
  result: McKittingResult,
  priorityLineIds: number[],
  onProgress?: (p: BatchLockProgress) => void,
): Promise<BatchLockProgress> {
  const byLine = new Map<number, McKittingItem>()
  for (const it of result.items || []) {
    const lid = Number(it.line_id || 0)
    if (lid > 0) byLine.set(lid, it)
  }

  const order = [...new Set(priorityLineIds.map((x) => Number(x) || 0).filter((x) => x > 0))]
  const progress: BatchLockProgress = {
    total: order.length,
    done: 0,
    ok: 0,
    skip: 0,
    fail: 0,
    errors: [],
  }
  onProgress?.({ ...progress, errors: [...progress.errors] })

  for (const lineId of order) {
    const it = byLine.get(lineId)
    if (!it) {
      progress.skip += 1
      progress.done += 1
      onProgress?.({ ...progress, errors: [...progress.errors] })
      continue
    }
    if (isItemLocked(it)) {
      progress.skip += 1
      progress.done += 1
      onProgress?.({ ...progress, errors: [...progress.errors] })
      continue
    }
    const soId = Number(it.so_id || 0)
    if (!(soId > 0)) {
      progress.fail += 1
      progress.done += 1
      progress.errors.push(`行 ${lineId} 缺少销售单`)
      onProgress?.({ ...progress, errors: [...progress.errors] })
      continue
    }
    const scopedSnap: McKittingResult = {
      ...result,
      items: (result.items || []).filter((x) => Number(x.line_id) === lineId),
      line_count: 1,
    }
    try {
      const res = await lockMcKittingSo(soId, scopedSnap, [lineId])
      // 回写内存结果，便于后续行看到已锁状态
      it.material_lock_status = 'posted'
      it.material_lock_status_label = res.status_label || '已锁料'
      it.material_lock_no = res.lock_no || ''
      it.material_lock_id = res.lock_id
      progress.ok += 1
    } catch (e) {
      progress.fail += 1
      const msg = e instanceof Error ? e.message : String(e || '锁料失败')
      const label = `${it.so_no || soId}/${it.material_code || lineId}`
      progress.errors.push(`${label}：${msg}`)
    }
    progress.done += 1
    onProgress?.({ ...progress, errors: [...progress.errors] })
  }
  return progress
}
