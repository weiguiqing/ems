import { onMounted, onUnmounted, ref, type Ref } from 'vue'

/**
 * MV-IDP5114（海康）等安卓 PDA 扫码接入：
 * 1) 键盘楔入（扫码工具输出=模拟键盘）— Chrome 浏览器最稳
 * 2) 广播 Intent（需原生壳/WebView 注入；浏览器内通常收不到）
 * 3) window 事件 / JSBridge 兜底
 */
export type PdaScanHandler = (code: string) => void

const HIK_ACTIONS = [
  'android.intent.ACTION_SCAN_OUTPUT',
  'com.service.scanner.data',
  'com.hikvision.scanner.action.SCAN_RESULT',
  'android.intent.ACTION_DECODE_DATA',
]

const HIK_EXTRAS = ['barcode', 'ScanCode', 'barcode_string', 'data', 'scannerdata', 'decode_data']

declare global {
  interface Window {
    __emsPdaScan?: (code: string) => void
    EMS_PDA?: { onScan?: (cb: (code: string) => void) => void }
  }
}

export function usePdaScanner(opts: {
  inputRef: Ref<{ focus?: () => void; $el?: HTMLElement } | null | undefined>
  enabled?: Ref<boolean> | (() => boolean)
  onScan: PdaScanHandler
  /** 防抖去重 ms */
  dedupeMs?: number
}) {
  const lastCode = ref('')
  const lastAt = ref(0)
  let broadcastCleanup: (() => void) | undefined

  function enabled() {
    if (!opts.enabled) return true
    return typeof opts.enabled === 'function' ? opts.enabled() : !!opts.enabled.value
  }

  function emit(raw: string) {
    const code = (raw || '').trim()
    if (!code || !enabled()) return
    const now = Date.now()
    if (code === lastCode.value && now - lastAt.value < (opts.dedupeMs ?? 400)) return
    lastCode.value = code
    lastAt.value = now
    opts.onScan(code)
  }

  function focusInput() {
    const el = opts.inputRef.value
    if (el?.focus) {
      el.focus()
      return
    }
    const input = document.querySelector('.pda-scan-input input, .pda-scan-input') as HTMLInputElement | null
    input?.focus()
  }

  function tryRegisterBroadcast() {
    // 仅在注入了 Android bridge 的壳里可用；纯 Chrome 会静默跳过
    try {
      const w = window as unknown as {
        plus?: { android?: { runtimeMainActivity?: () => unknown; importClass?: (n: string) => unknown; implements?: (...a: unknown[]) => unknown } }
      }
      if (!w.plus?.android?.runtimeMainActivity) return
      const plusAndroid = w.plus.android
      const main = plusAndroid.runtimeMainActivity!()
      const IntentFilter = plusAndroid.importClass!('android.content.IntentFilter') as new () => {
        addAction: (a: string) => void
      }
      const filter = new IntentFilter()
      for (const a of HIK_ACTIONS) filter.addAction(a)
      const receiver = plusAndroid.implements!(
        'io.dcloud.feature.internal.reflect.BroadcastReceiver',
        {
          onReceive: (_ctx: unknown, intent: { getStringExtra?: (k: string) => string }) => {
            plusAndroid.importClass!(intent)
            for (const key of HIK_EXTRAS) {
              const v = intent.getStringExtra?.(key)
              if (v) {
                emit(v)
                return
              }
            }
          },
        },
      )
      // @ts-expect-error plus android register
      main.registerReceiver(receiver, filter)
      broadcastCleanup = () => {
        try {
          // @ts-expect-error plus android unregister
          main.unregisterReceiver(receiver)
        } catch {
          /* ignore */
        }
      }
    } catch {
      /* 非 5+ / 无桥接 */
    }
  }

  function onWindowScan(ev: Event) {
    const detail = (ev as CustomEvent).detail
    const code = typeof detail === 'string' ? detail : detail?.code || detail?.barcode || ''
    if (code) emit(String(code))
  }

  function onMessage(ev: MessageEvent) {
    const d = ev.data
    if (!d) return
    if (typeof d === 'string' && d.startsWith('SCAN:')) emit(d.slice(5))
    else if (d.type === 'pda-scan' && d.code) emit(String(d.code))
  }

  onMounted(() => {
    window.__emsPdaScan = emit
    if (window.EMS_PDA?.onScan) window.EMS_PDA.onScan(emit)
    window.addEventListener('ems-pda-scan', onWindowScan as EventListener)
    window.addEventListener('message', onMessage)
    tryRegisterBroadcast()
    focusInput()
  })

  onUnmounted(() => {
    if (window.__emsPdaScan === emit) delete window.__emsPdaScan
    window.removeEventListener('ems-pda-scan', onWindowScan as EventListener)
    window.removeEventListener('message', onMessage)
    broadcastCleanup?.()
  })

  return { emit, focusInput, lastCode }
}
