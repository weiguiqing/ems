export interface AuthUser {
  username: string
  role: string
  department?: string | null
  display_name?: string | null
  must_change_password?: boolean
  module_pages?: string[] | null
  module_pages_mode?: string | null
  module_actions?: Record<string, string[]> | null
}

export interface AuthStatus {
  authenticated: boolean
  username?: string
  role?: string
  department?: string | null
  display_name?: string | null
  must_change_password?: boolean
  module_pages?: string[] | null
  module_pages_mode?: string | null
  module_actions?: Record<string, string[]> | null
}

export interface LoginResponse extends AuthUser {
  token: string
  message?: string
  must_change_password?: boolean
}
