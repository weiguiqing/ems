/**
 * 工位扫码语音（不阻塞扫码热路径）：
 * - 优先播预录中文：通过 / 已扫过 / 失败
 * - 录音失败再退回 pass/fall 提示音 + 浏览器 TTS
 */

/** 缓存戳：强制工位机拉新加响的预录 */
const VER = 'loud5'
const PHRASE_OK = `/static/sounds/scan_ok.mp3?v=${VER}`
const PHRASE_DUP = `/static/sounds/scan_dup.mp3?v=${VER}`
const PHRASE_NG = `/static/sounds/scan_ng.mp3?v=${VER}`
const PASS_URL = `/static/sounds/pass.wav?v=${VER}`
const FALL_URL = `/static/sounds/fall.wav?v=${VER}`

/** 相对浏览器 100% 再增益（车间嘈杂；HTMLAudio.volume 最大只能到 1） */
const PLAY_GAIN = 5

let phraseOk: HTMLAudioElement | null = null
let phraseDup: HTMLAudioElement | null = null
let phraseNg: HTMLAudioElement | null = null
let passAudio: HTMLAudioElement | null = null
let fallAudio: HTMLAudioElement | null = null
let unlocked = false
let unlockBound = false
let speakTimer: number | null = null
let activeClone: HTMLAudioElement | null = null
let audioCtx: AudioContext | null = null
const gainedEls = new WeakSet<HTMLAudioElement>()

function ensureAudio() {
  if (!phraseOk) {
    phraseOk = new Audio(PHRASE_OK)
    phraseOk.preload = 'auto'
    phraseOk.volume = 1
  }
  if (!phraseDup) {
    phraseDup = new Audio(PHRASE_DUP)
    phraseDup.preload = 'auto'
    phraseDup.volume = 1
  }
  if (!phraseNg) {
    phraseNg = new Audio(PHRASE_NG)
    phraseNg.preload = 'auto'
    phraseNg.volume = 1
  }
  if (!passAudio) {
    passAudio = new Audio(PASS_URL)
    passAudio.preload = 'auto'
    passAudio.volume = 1
  }
  if (!fallAudio) {
    fallAudio = new Audio(FALL_URL)
    fallAudio.preload = 'auto'
    fallAudio.volume = 1
  }
}

function getAudioCtx(): AudioContext | null {
  if (typeof window === 'undefined') return null
  const Ctx =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
  if (!Ctx) return null
  if (!audioCtx) audioCtx = new Ctx()
  return audioCtx
}

/** 给单个 Audio 挂增益节点（每个元素只能挂一次） */
function attachLoudGain(el: HTMLAudioElement) {
  if (gainedEls.has(el)) return
  const ctx = getAudioCtx()
  if (!ctx) return
  try {
    if (ctx.state === 'suspended') void ctx.resume()
    const src = ctx.createMediaElementSource(el)
    const gain = ctx.createGain()
    gain.gain.value = PLAY_GAIN
    src.connect(gain)
    gain.connect(ctx.destination)
    gainedEls.add(el)
  } catch {
    /* 已连接或环境不支持则忽略，仍可走默认播放 */
  }
}

function warmVoices() {
  if (typeof speechSynthesis === 'undefined') return
  try {
    speechSynthesis.getVoices()
  } catch {
    /* ignore */
  }
}

function pickZhVoice(): SpeechSynthesisVoice | null {
  if (typeof speechSynthesis === 'undefined') return null
  let voices: SpeechSynthesisVoice[] = []
  try {
    voices = speechSynthesis.getVoices() || []
  } catch {
    return null
  }
  return (
    voices.find((v) => /zh[-_]?CN/i.test(v.lang) && /huihui|yaoyao|xiaoxiao|xiaoyi|chinese/i.test(v.name)) ||
    voices.find((v) => /zh[-_]?CN/i.test(v.lang)) ||
    voices.find((v) => /^zh/i.test(v.lang)) ||
    null
  )
}

async function playEl(el: HTMLAudioElement): Promise<boolean> {
  el.volume = 1
  attachLoudGain(el)
  const ctx = getAudioCtx()
  if (ctx && ctx.state === 'suspended') {
    try {
      await ctx.resume()
    } catch {
      /* ignore */
    }
  }
  try {
    if (activeClone) {
      try {
        activeClone.pause()
      } catch {
        /* ignore */
      }
      activeClone = null
    }
    el.pause()
    el.currentTime = 0
    await el.play()
    unlocked = true
    return true
  } catch {
    try {
      const clone = el.cloneNode(true) as HTMLAudioElement
      clone.volume = 1
      attachLoudGain(clone)
      activeClone = clone
      await clone.play()
      unlocked = true
      return true
    } catch {
      return false
    }
  }
}

/** 首次点击/按键解锁音频（浏览器自动播放策略） */
export function unlockScanVoice() {
  ensureAudio()
  warmVoices()
  const ctx = getAudioCtx()
  if (ctx && ctx.state === 'suspended') void ctx.resume()
  try {
    if (!phraseOk) return
    const a = phraseOk
    attachLoudGain(a)
    const prev = a.volume
    a.volume = 0.01
    void a
      .play()
      .then(() => {
        a.pause()
        a.currentTime = 0
        a.volume = 1
        unlocked = true
      })
      .catch(() => {
        a.volume = prev
      })
  } catch {
    /* ignore */
  }
}

function bindUnlockOnce() {
  if (unlockBound || typeof window === 'undefined') return
  unlockBound = true
  const once = () => {
    unlockScanVoice()
    window.removeEventListener('pointerdown', once, true)
    window.removeEventListener('keydown', once, true)
  }
  window.addEventListener('pointerdown', once, true)
  window.addEventListener('keydown', once, true)
}

/** 打开扫码页时预加载 */
export function preloadScanVoice() {
  ensureAudio()
  warmVoices()
  bindUnlockOnce()
  if (typeof speechSynthesis !== 'undefined') {
    try {
      speechSynthesis.addEventListener('voiceschanged', warmVoices)
    } catch {
      /* ignore */
    }
  }
  for (const a of [phraseOk, phraseDup, phraseNg, passAudio, fallAudio]) {
    if (!a) continue
    try {
      a.volume = 1
      a.load()
      attachLoudGain(a)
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

function canonicalScanPhrase(message: string, kind: 'ok' | 'warn' | 'err'): string {
  const raw = (message || '').trim()
  if (kind === 'ok') return '通过'
  if (kind === 'warn') return /已扫/.test(raw) || !raw ? '已扫过' : raw.includes('已扫') ? '已扫过' : '已扫过'
  if (/不一致/.test(raw)) return '不一致'
  return '失败'
}

function phraseAudioFor(kind: 'ok' | 'warn' | 'err', text: string): HTMLAudioElement {
  ensureAudio()
  if (kind === 'ok') return phraseOk!
  if (kind === 'warn') return phraseDup!
  if (text === '不一致') return phraseNg!
  return phraseNg!
}

function speakText(text: string) {
  if (typeof speechSynthesis === 'undefined') return
  warmVoices()
  const utter = new SpeechSynthesisUtterance(text)
  utter.lang = 'zh-CN'
  utter.rate = 1.0
  utter.volume = 1
  const voice = pickZhVoice()
  if (voice) utter.voice = voice
  if (speakTimer != null) {
    window.clearTimeout(speakTimer)
    speakTimer = null
  }
  try {
    speechSynthesis.cancel()
  } catch {
    /* ignore */
  }
  speakTimer = window.setTimeout(() => {
    speakTimer = null
    try {
      if (speechSynthesis.paused) speechSynthesis.resume()
      speechSynthesis.speak(utter)
    } catch {
      /* ignore */
    }
  }, 60)
}

/**
 * 扫码结果播报：预录中文优先；失败则提示音 + TTS。
 * kind: ok→通过 / warn→已扫过 / err→失败
 */
export function speakScanMessage(message: string, kind: 'ok' | 'warn' | 'err' = 'ok') {
  const text = canonicalScanPhrase(message, kind)
  const primary = phraseAudioFor(kind, text)
  void (async () => {
    const ok = await playEl(primary)
    if (!ok) {
      // 预录播不出：退回旧提示音 + TTS
      if (kind === 'ok') await playEl(passAudio!)
      else await playEl(fallAudio!)
      speakText(text)
    }
  })()
}

export function isScanVoiceUnlocked() {
  return unlocked
}
