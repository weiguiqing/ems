import { useAuthStore } from '@/stores/auth'
import { canAction, type MrsAction } from '@/perms'

export function usePerms() {
  const auth = useAuthStore()
  function can(page: string, action: MrsAction = 'view') {
    return canAction(auth.user, page, action)
  }
  return { can }
}
