import { apiFetch } from '@/api/http'

export type SysTodoItem = {
  id: number
  biz_type: string
  biz_id: string
  to_user: string
  from_user?: string
  title: string
  summary?: string
  path?: string
  status: string
  created_at?: string | null
  done_at?: string | null
}

export async function fetchTodoCount() {
  return apiFetch<{ count: number }>('/todos/count')
}

export async function fetchMyTodos(status = 'unread', limit = 50) {
  return apiFetch<{ items: SysTodoItem[] }>(
    `/todos/mine?status=${encodeURIComponent(status)}&limit=${limit}`,
  )
}

export async function ackTodo(todoId: number) {
  return apiFetch<SysTodoItem>(`/todos/${todoId}/ack`, { method: 'POST' })
}
