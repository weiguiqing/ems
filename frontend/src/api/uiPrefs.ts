import { apiFetch } from '@/api/http'

export type UiPrefPayload = Record<string, unknown>

export async function fetchUiPref(prefKey: string) {
  return apiFetch<{ pref_key: string; payload: UiPrefPayload }>(
    `/auth/ui-prefs/${encodeURIComponent(prefKey)}`,
  )
}

export async function saveUiPref(prefKey: string, payload: UiPrefPayload) {
  return apiFetch<{ pref_key: string; payload: UiPrefPayload }>(
    `/auth/ui-prefs/${encodeURIComponent(prefKey)}`,
    {
      method: 'PUT',
      body: JSON.stringify({ payload }),
    },
  )
}
