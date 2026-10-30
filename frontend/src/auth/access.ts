/** 登录后默认首页（库管王风格首页） */
export function defaultHomePath(_user?: { username?: string | null; role?: string | null } | null): string {
  return '/home'
}

export function isEngPushUser(_user?: { username?: string | null; role?: string | null } | null): boolean {
  return false
}

/** 发货审批（已下线成品发货过渡页，保留函数避免旧引用报错） */
export function isShipApprover(_user?: { username?: string | null; role?: string | null } | null): boolean {
  return false
}

export function isShipLabelPopupUser(
  _user?: { username?: string | null; role?: string | null } | null,
): boolean {
  return false
}
