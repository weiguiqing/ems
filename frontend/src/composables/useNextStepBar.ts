import { computed, ref } from 'vue'
import type { NextStepTarget } from '@/utils/nextStep'

export type NextStepBarState = {
  message: string
  primary: NextStepTarget
  secondary?: NextStepTarget
  type?: 'success' | 'warning' | 'info'
  at: number
}

const state = ref<NextStepBarState | null>(null)

export function setNextStepBar(payload: Omit<NextStepBarState, 'at'> | null) {
  if (!payload) {
    state.value = null
    return
  }
  state.value = { ...payload, at: Date.now() }
}

export function clearNextStepBar() {
  state.value = null
}

export function useNextStepBar() {
  return {
    bar: computed(() => state.value),
    set: setNextStepBar,
    clear: clearNextStepBar,
  }
}
