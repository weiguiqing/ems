/**
 * 全局增强 Element Plus 表格：
 * - 有 prop 的列默认可排序
 * - 表头增加「筛选/排序」按钮（文本包含筛选）
 *
 * 单列关闭：<el-table-column ems-tools="off" ...>
 * 整表关闭：<el-table ems-tools="off" ...>
 */
import {
  defineComponent,
  h,
  inject,
  provide,
  ref,
  type App,
  type Slot,
} from 'vue'
import { ElTable, ElTableColumn } from 'element-plus'
import EmsThMenu from '@/components/table/EmsThMenu.vue'
import {
  EMS_TABLE_SERVER_FILTER,
  type EmsTableServerFilterFn,
} from '@/components/table/emsTableKeys'

const EMS_TABLE_TOOLS_KEY = 'emsTableToolsEnabled'

function isOff(val: unknown): boolean {
  if (val === false || val === 0) return true
  if (val == null) return false
  const s = String(val).trim().toLowerCase()
  return s === 'off' || s === 'false' || s === '0' || s === 'no'
}

function columnProp(attrs: Record<string, unknown>): string {
  const p = attrs.prop ?? attrs['ems-prop'] ?? attrs.emsProp
  return p != null ? String(p).trim() : ''
}

function shouldEnhanceColumn(attrs: Record<string, unknown>): boolean {
  if (isOff(attrs['ems-tools'] ?? attrs.emsTools)) return false
  const type = attrs.type != null ? String(attrs.type) : ''
  if (type === 'selection' || type === 'index' || type === 'expand') return false
  if (!columnProp(attrs)) return false
  const label = attrs.label != null ? String(attrs.label) : ''
  if (/^(操作|选择|序号|#)$/.test(label.trim())) return false
  return true
}

function wrapHeaderSlot(
  slots: Record<string, Slot | undefined>,
  prop: string,
  label: string,
): Record<string, Slot | undefined> {
  const prev = slots.header
  return {
    ...slots,
    header: (scope: any) => {
      const column = scope?.column
      const title = prev
        ? prev(scope)
        : column?.label != null && String(column.label)
          ? column.label
          : label
      return h('div', { class: 'ems-th' }, [
        h('span', { class: 'ems-th-label' }, title as any),
        h(EmsThMenu, { prop, column }),
      ])
    },
  }
}

function forwardRefExpose(innerRef: { value: any }) {
  return new Proxy(
    {},
    {
      get(_t, key) {
        const inst = innerRef.value
        if (inst == null) return undefined
        const val = inst[key as string]
        return typeof val === 'function' ? val.bind(inst) : val
      },
      set(_t, key, value) {
        if (innerRef.value) {
          innerRef.value[key as string] = value
          return true
        }
        return false
      },
      has(_t, key) {
        return innerRef.value != null && key in innerRef.value
      },
      ownKeys() {
        return innerRef.value ? Reflect.ownKeys(innerRef.value) : []
      },
      getOwnPropertyDescriptor(_t, key) {
        if (!innerRef.value) return undefined
        return {
          configurable: true,
          enumerable: true,
          value: innerRef.value[key as string],
        }
      },
    },
  )
}

const EnhancedTable = defineComponent({
  name: 'ElTable',
  inheritAttrs: false,
  setup(_, { attrs, slots, expose }) {
    const enabled = !isOff(attrs['ems-tools'] ?? attrs.emsTools)
    provide(EMS_TABLE_TOOLS_KEY, enabled)
    // @ems-filter → onEmsFilter；分页列表用服务端筛，避免只滤当前页
    provide(EMS_TABLE_SERVER_FILTER, ((payload) => {
      const fn = (attrs as any).onEmsFilter as EmsTableServerFilterFn | undefined
      if (typeof fn === 'function') return fn(payload)
      return false
    }) as EmsTableServerFilterFn)
    const innerRef = ref<any>(null)
    expose(forwardRefExpose(innerRef))
    return () => {
      const rest: Record<string, unknown> = { ...attrs }
      delete rest['ems-tools']
      delete rest.emsTools
      delete rest.onEmsFilter
      return h(ElTable, { ...rest, ref: innerRef }, slots)
    }
  },
})

const EnhancedTableColumn = defineComponent({
  name: 'ElTableColumn',
  inheritAttrs: false,
  setup(_, { attrs, slots }) {
    const tableEnabled = inject(EMS_TABLE_TOOLS_KEY, true)
    return () => {
      const raw = attrs as Record<string, unknown>
      const rest: Record<string, unknown> = { ...raw }
      delete rest['ems-tools']
      delete rest.emsTools

      const enhance = tableEnabled !== false && shouldEnhanceColumn(raw)
      if (enhance) {
        const prop = columnProp(raw)
        // 仅写了 ems-prop 时补上 prop，供 Element 排序/筛选识别
        if (!rest.prop && prop) rest.prop = prop
        delete rest['ems-prop']
        delete rest.emsProp
        if (rest.sortable === undefined) rest.sortable = true
        const label = rest.label != null ? String(rest.label) : ''
        return h(ElTableColumn, rest, wrapHeaderSlot(slots as any, prop, label))
      }
      return h(ElTableColumn, rest, slots)
    }
  },
})

export function installEmsTableEnhance(app: App) {
  app.component('ElTable', EnhancedTable)
  app.component('ElTableColumn', EnhancedTableColumn)
  app.component('el-table', EnhancedTable)
  app.component('el-table-column', EnhancedTableColumn)
}
