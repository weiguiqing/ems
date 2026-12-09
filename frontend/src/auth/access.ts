/** 登录后默认首页（库管王风格首页） */
export function defaultHomePath(_user?: { username?: string | null; role?: string | null } | null): string {
  return '/home'
}

export function isEngPushUser(_user?: { username?: string | null; role?: string | null } | null): boolean {
  return false
}

/** 发货审批人：与 backend system_auth.is_ship_approver_username 对齐（含角色 admin） */
export function isShipApprover(user?: { username?: string | null; role?: string | null } | null): boolean {
  if ((user?.role || '').trim().toLowerCase() === 'admin') return true
  const name = (user?.username || '').trim().toLowerCase()
  if (!name) return false
  return (
    name === 'admin' ||
    name === 'wgq' ||
    name === 'dx001' ||
    name === 'dx002' ||
    name === '10033' ||
    name.endsWith('approve')
  )
}

export function isShipLabelPopupUser(
  _user?: { username?: string | null; role?: string | null } | null,
): boolean {
  return false
}
