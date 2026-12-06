import { computed, type ComputedRef } from 'vue'
import { usePerms } from '@/composables/usePerms'

/** 单页 MRS 权限快捷封装：按钮/列表统一 canAdd/canEdit/... */
export function usePagePerms(pageKey: string | ComputedRef<string>) {
  const { can } = usePerms()
  const key = computed(() => (typeof pageKey === 'string' ? pageKey : pageKey.value))
  return {
    can,
    pageKey: key,
    canView: computed(() => can(key.value, 'view')),
    canAdd: computed(() => can(key.value, 'add')),
    canEdit: computed(() => can(key.value, 'edit')),
    canDelete: computed(() => can(key.value, 'delete')),
    canAudit: computed(() => can(key.value, 'audit')),
    canUnaudit: computed(() => can(key.value, 'unaudit')),
    canExport: computed(() => can(key.value, 'export')),
    /** 列表右侧「操作」列：角色勾选「操作列」才显示 */
    canOps: computed(() => can(key.value, 'ops')),
  }
}
