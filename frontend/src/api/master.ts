import { ApiError, apiFetch } from './http'

export type CertKind = 'business' | 'org' | 'tax'

export type Partner = {
  id: number
  code: string
  name: string
  short_name?: string
  contact?: string
  phone?: string
  address?: string
  tax_no?: string
  remark?: string
  is_active: boolean
  cert_business?: string
  cert_org?: string
  cert_tax?: string
  cert_business_url?: string
  cert_org_url?: string
  cert_tax_url?: string
  /** 同客户最近一单税率；录单默认带出 */
  default_tax_rate?: number | null
  /** 后端脱敏：非全量账号看不到联系人/税号/三证等 */
  detail_restricted?: boolean
}

export type Warehouse = {
  id: number
  code: string
  name: string
  wh_type: string
  remark?: string
  is_active: boolean
  sort_no: number
}

export type StockOwnerBalance = {
  owner: string
  owner_label: string
  qty: number
  locked_qty?: number
  line_count?: number
}

export type StockProduct = {
  id: number
  material_code: string
  material_name: string
  spec?: string
  unit?: string
  category?: string
  can_stock: boolean
  safety_qty: number
  /** 各货主合计结存 */
  stock_qty?: number
  /** 锁定数量合计 */
  locked_qty?: number
  /** 可用 = 库存 - 锁定 */
  available_qty?: number
  /** 分货主结存：自购 / 客户码 */
  owners?: StockOwnerBalance[]
  /** MC：purchase|customer|none */
  supply_mode?: string
  /** PC：make|outsource */
  make_mode?: string
  remark?: string
  is_active: boolean
  /** 是否已在产品主档 */
  in_catalog?: boolean
}

export type PriceItem = {
  id: number
  price_type: string
  customer_id?: number | null
  material_code: string
  material_name?: string
  unit_price: number
  currency?: string
  effective_from?: string
  effective_to?: string
  remark?: string
  is_active: boolean
}

export type DocNumberRule = {
  doc_type: string
  prefix: string
  name: string
  date_fmt: string
  seq_width: number
  last_date: string
  last_seq: number
}

export function bootstrapMaster() {
  return apiFetch<{ ok: boolean; seeded: Record<string, number>; message: string }>('/master/bootstrap')
}

export function fetchCustomers(params: { q?: string; active_only?: boolean } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.active_only === false) qs.set('active_only', 'false')
  const s = qs.toString()
  return apiFetch<{ total: number; items: Partner[] }>(`/master/customers${s ? `?${s}` : ''}`)
}

export function fetchCustomer(id: number) {
  return apiFetch<Partner>(`/master/customers/${id}`)
}

/** 客户代码匹配（支持 061→A061），带出名称与默认税率 */
export function fetchCustomerByCode(code: string) {
  const q = new URLSearchParams({ code: code.trim() })
  return apiFetch<Partner>(`/master/customers/by-code?${q}`)
}

export function saveCustomer(body: Omit<Partner, 'id'> & { id?: number }) {
  const payload = {
    code: body.code,
    name: body.name,
    short_name: body.short_name || '',
    contact: body.contact || '',
    phone: body.phone || '',
    address: body.address || '',
    tax_no: body.tax_no || '',
    remark: body.remark || '',
    is_active: body.is_active,
  }
  if (body.id) {
    return apiFetch<Partner>(`/master/customers/${body.id}`, { method: 'PUT', body: JSON.stringify(payload) })
  }
  return apiFetch<Partner>('/master/customers', { method: 'POST', body: JSON.stringify(payload) })
}

export function deleteCustomer(id: number) {
  return apiFetch<{ ok: boolean }>(`/master/customers/${id}`, { method: 'DELETE' })
}

export async function uploadCustomerCert(id: number, kind: CertKind, file: File) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const fd = new FormData()
  fd.append('file', file)
  const res = await fetch(`/api/master/customers/${id}/certs/${kind}`, {
    method: 'POST',
    headers: token ? { 'X-Auth-Token': token } : {},
    body: fd,
  })
  if (!res.ok) {
    let msg = res.statusText
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') msg = body.detail
    } catch {
      /* ignore */
    }
    throw new ApiError(msg, res.status)
  }
  return res.json() as Promise<Partner>
}

export function deleteCustomerCert(id: number, kind: CertKind) {
  return apiFetch<Partner>(`/master/customers/${id}/certs/${kind}`, { method: 'DELETE' })
}

export function fetchSuppliers(params: { q?: string; active_only?: boolean } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.active_only === false) qs.set('active_only', 'false')
  const s = qs.toString()
  return apiFetch<{ total: number; items: Partner[] }>(`/master/suppliers${s ? `?${s}` : ''}`)
}

export function fetchSupplier(id: number) {
  return apiFetch<Partner>(`/master/suppliers/${id}`)
}

export function saveSupplier(body: Omit<Partner, 'id'> & { id?: number }) {
  if (body.id) {
    const { id, ...rest } = body
    return apiFetch<Partner>(`/master/suppliers/${id}`, { method: 'PUT', body: JSON.stringify(rest) })
  }
  return apiFetch<Partner>('/master/suppliers', { method: 'POST', body: JSON.stringify(body) })
}

export function deleteSupplier(id: number) {
  return apiFetch<{ ok: boolean }>(`/master/suppliers/${id}`, { method: 'DELETE' })
}

export function fetchWarehouses(activeOnly = true) {
  return apiFetch<{ total: number; items: Warehouse[] }>(
    `/master/warehouses?active_only=${activeOnly ? 'true' : 'false'}`,
  )
}

export function saveWarehouse(body: Omit<Warehouse, 'id'> & { id?: number }) {
  if (body.id) {
    const { id, ...rest } = body
    return apiFetch<Warehouse>(`/master/warehouses/${id}`, { method: 'PUT', body: JSON.stringify(rest) })
  }
  return apiFetch<Warehouse>('/master/warehouses', { method: 'POST', body: JSON.stringify(body) })
}

export function fetchStockProducts(
  params: {
    q?: string
    active_only?: boolean
    has_stock?: boolean
    owner?: string
    page?: number
    page_size?: number
    limit?: number
  } = {},
) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.active_only === false) qs.set('active_only', 'false')
  if (params.has_stock) qs.set('has_stock', 'true')
  if (params.owner) qs.set('owner', params.owner)
  if (params.page) qs.set('page', String(params.page))
  if (params.page_size) qs.set('page_size', String(params.page_size))
  if (params.limit) qs.set('limit', String(params.limit))
  const s = qs.toString()
  return apiFetch<{ total: number; items: StockProduct[]; page?: number; page_size?: number }>(
    `/master/stock-products${s ? `?${s}` : ''}`,
    { timeoutMs: 60000 },
  )
}

export function fetchStockOwners(params: { include_zero?: boolean } = {}) {
  const qs = new URLSearchParams()
  if (params.include_zero) qs.set('include_zero', 'true')
  const s = qs.toString()
  return apiFetch<{ total: number; items: StockOwnerBalance[] }>(`/master/stock-owners${s ? `?${s}` : ''}`)
}

export type StockProductIssueRow = {
  doc_id?: number
  doc_no: string
  kind: string
  kind_label?: string
  status: string
  status_label?: string
  mo_id?: number
  mo_no: string
  so_no?: string
  pcba_code?: string
  pcba_name?: string
  work_line?: string
  work_line_smt?: string
  work_line_dip?: string
  stock_owner?: string
  stock_owner_label?: string
  material_code: string
  material_name: string
  qty: number
  unit: string
  remark?: string
  doc_remark?: string
  created_by?: string
  confirmed_by?: string
  created_at?: string
  confirmed_at?: string | null
}

/** 货品编号匹配（支持 14062498→B14062498），带出名称/规格/单位 */
export function fetchStockProductByCode(code: string) {
  const q = new URLSearchParams({ code: code.trim() })
  return apiFetch<StockProduct>(`/master/stock-products/by-code?${q}`)
}

export function fetchStockProductIssues(code: string, limit = 100) {
  return apiFetch<{
    material_code: string
    stock_qty: number
    total: number
    owners?: Array<{ owner: string; owner_label: string; qty: number }>
    items: StockProductIssueRow[]
  }>(`/master/stock-products/by-code/${encodeURIComponent(code)}/issues?limit=${limit}`)
}

export type StockProductLockRow = {
  lock_id: number
  lock_no: string
  so_id?: number | null
  so_no: string
  mo_no: string
  mo_nos?: string[]
  owner: string
  qty: number
  process?: string
  kit_status?: string
  kit_status_label?: string
  locked_by?: string
  locked_at?: string
  remark?: string
}

/** 料号当前锁料占用（销售单/加工单/锁料单） */
export function fetchStockProductLocks(code: string) {
  return apiFetch<{
    material_code: string
    stock_qty: number
    locked_qty: number
    hold_qty: number
    orphan_locked_qty: number
    hint?: string
    total: number
    items: StockProductLockRow[]
  }>(`/master/stock-products/by-code/${encodeURIComponent(code)}/locks`)
}

export function saveStockProduct(body: Omit<StockProduct, 'id'> & { id?: number }) {
  if (body.id) {
    const { id, ...rest } = body
    return apiFetch<StockProduct>(`/master/stock-products/${id}`, { method: 'PUT', body: JSON.stringify(rest) })
  }
  return apiFetch<StockProduct>('/master/stock-products', { method: 'POST', body: JSON.stringify(body) })
}

export function deleteStockProduct(id: number) {
  return apiFetch<{ ok: boolean }>(`/master/stock-products/${id}`, { method: 'DELETE' })
}

export function fetchPrices(params: { q?: string; price_type?: string; active_only?: boolean } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.price_type) qs.set('price_type', params.price_type)
  if (params.active_only === false) qs.set('active_only', 'false')
  const s = qs.toString()
  return apiFetch<{ total: number; items: PriceItem[] }>(`/master/prices${s ? `?${s}` : ''}`)
}

export function savePrice(body: Omit<PriceItem, 'id'> & { id?: number }) {
  if (body.id) {
    const { id, ...rest } = body
    return apiFetch<PriceItem>(`/master/prices/${id}`, { method: 'PUT', body: JSON.stringify(rest) })
  }
  return apiFetch<PriceItem>('/master/prices', { method: 'POST', body: JSON.stringify(body) })
}

export function deletePrice(id: number) {
  return apiFetch<{ ok: boolean }>(`/master/prices/${id}`, { method: 'DELETE' })
}

export function fetchDocNumbers() {
  return apiFetch<{ items: DocNumberRule[] }>('/master/doc-numbers')
}

export function previewDocNumber(doc_type: string) {
  return apiFetch<{ doc_type: string; doc_no: string }>('/master/doc-numbers/preview', {
    method: 'POST',
    body: JSON.stringify({ doc_type }),
  })
}
