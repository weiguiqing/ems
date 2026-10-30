/** 扫码语音：把屏幕上的那句话用中文念出来。没有语音引擎时才退回 PASS / FALL。 */

const PASS_URL = '/static/sounds/pass.wav'
const FALL_URL = '/static/sounds/fall.wav'

let passAudio: HTMLAudioElement | null = null
let fallAudio: HTMLAudioElement | null = null
let unlocked = false

function ensureAudio() {
  if (!passAudio) {
    passAudio = new Audio(PASS_URL)
    passAudio.preload = 'auto'
  }
  if (!fallAudio) {
    fallAudio = new Audio(FALL_URL)
    fallAudio.preload = 'auto'
  }
}

function warmVoices() {
  if (typeof speechSynthesis === 'undefined') return
  speechSynthesis.getVoices()
}

function pickZhVoice(): SpeechSynthesisVoice | null {
  if (typeof speechSynthesis === 'undefined') return null
  const voices = speechSynthesis.getVoices()
  return (
    voices.find((v) => /zh[-_]?CN/i.test(v.lang) && /huihui|yaoyao|xiaoxiao|chinese/i.test(v.name)) ||
    voices.find((v) => /zh[-_]?CN/i.test(v.lang)) ||
    voices.find((v) => /^zh/i.test(v.lang)) ||
    null
  )
}

/** 打开扫码页时预加载录音，并拉一次中文语音列表 */
export function preloadScanVoice() {
  ensureAudio()
  warmVoices()
  try {
    passAudio!.load()
    fallAudio!.load()
  } catch {
    /* ignore */
  }
}

async function playEl(el: HTMLAudioElement) {
  try {
    el.pause()
    el.currentTime = 0
    await el.play()
    unlocked = true
  } catch {
    // 自动播放被拦时：克隆再试一次；仍失败则静默（用户已操作过一般可播）
    try {
      const clone = el.cloneNode(true) as HTMLAudioElement
      clone.volume = 1
      await clone.play()
      unlocked = true
    } catch {
      /* ignore */
    }
  }
}

export function playScanPass() {
  ensureAudio()
  void playEl(passAudio!)
}

export function playScanFall() {
  ensureAudio()
  void playEl(fallAudio!)
}

export function playScanResult(ok: boolean) {
  if (ok) playScanPass()
  else playScanFall()
}

/** 把屏幕上的那句话念出来。没有语音引擎时才退回 PASS / FALL。 */
export function speakScanMessage(message: string, kind: 'ok' | 'warn' | 'err' = 'ok') {
  const text = (message || '').trim() || (kind === 'ok' ? '通过' : '不能过站')
  if (typeof speechSynthesis === 'undefined') {
    if (kind === 'ok') playScanPass()
    else playScanFall()
    return
  }
  warmVoices()
  const utter = new SpeechSynthesisUtterance(text)
  utter.lang = 'zh-CN'
  utter.rate = 1.05
  const voice = pickZhVoice()
  if (voice) utter.voice = voice
  // 同一轮里先 cancel 再 speak，Chrome 会把这句丢掉，所以延后一点再念
  speechSynthesis.cancel()
  window.setTimeout(() => {
    if (speechSynthesis.paused) speechSynthesis.resume()
    speechSynthesis.speak(utter)
  }, 80)
}

/** 供调试：是否已成功播过 */
export function isScanVoiceUnlocked() {
  return unlocked
}
