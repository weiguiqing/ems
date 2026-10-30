<template>
  <div class="board-spirit" aria-live="polite">
    <Teleport to="body">
      <div
        v-show="chatOpen"
        class="bs-panel"
        :style="panelStyle"
        role="dialog"
        aria-label="景立创智能助手 · 操作问答"
      >
        <header class="bs-panel-head">
          <div class="bs-panel-title">
            <span class="bs-panel-dot" />
            景立创智能助手
            <small>问系统操作</small>
          </div>
          <button type="button" class="bs-icon-btn" title="关闭" @click="closeChat">×</button>
        </header>
        <div ref="msgBox" class="bs-messages">
          <div v-for="(m, i) in messages" :key="i" class="bs-msg" :class="m.role">
            <div class="bs-bubble">{{ m.text }}</div>
            <button
              v-if="m.path"
              type="button"
              class="bs-goto"
              @click="goPath(m.path!, m.pathLabel)"
            >
              {{ m.pathLabel || '打开页面' }} →
            </button>
          </div>
        </div>
        <div class="bs-chips">
          <button v-for="c in chips" :key="c" type="button" class="bs-chip" @click="ask(c)">
            {{ c }}
          </button>
        </div>
        <form class="bs-input-row" @submit.prevent="onSubmit">
          <input
            v-model="input"
            type="text"
            class="bs-input"
            placeholder="例如：扫码入库怎么做？"
            maxlength="120"
            autocomplete="off"
          />
          <button type="submit" class="bs-send" :disabled="!input.trim()">问</button>
        </form>
      </div>
    </Teleport>

    <div
      class="bs-pet"
      :class="{ running: isRunning, paused: !isRunning }"
      :style="petStyle"
      @pointerdown="onPointerDown"
      @pointerenter="onHoverEnter"
      @pointerleave="onHoverLeave"
      title="鼠标碰到会停 · 点我问操作 · 可拖动"
    >
      <div class="bs-figure" :style="{ transform: `scaleX(${facing})` }">
        <div class="bs-shadow" />

        <!-- 站住：完整立绘 -->
        <img
          v-show="!isRunning"
          class="bs-img idle"
          :src="horseUrl"
          alt=""
          draggable="false"
        />

        <!-- 奔跑：裁掉静站腿 + 四蹄相位动画 -->
        <div v-show="isRunning" class="bs-run">
          <div class="bs-body-clip">
            <img class="bs-img run" :src="horseUrl" alt="" draggable="false" />
          </div>
          <svg class="bs-legs" viewBox="0 0 120 44" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
            <defs>
              <linearGradient id="legNear" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#f1f5f9" />
                <stop offset="100%" stop-color="#94a3b8" />
              </linearGradient>
              <linearGradient id="legFar" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#cbd5e1" />
                <stop offset="100%" stop-color="#64748b" />
              </linearGradient>
            </defs>

            <!-- 远侧后腿 / 前腿 -->
            <g class="leg hind-far">
              <g class="thigh">
                <rect x="78" y="2" width="7" height="14" rx="3" fill="url(#legFar)" />
                <circle cx="81.5" cy="3.5" r="3" fill="#0f172a" stroke="#22d3ee" stroke-width="1.3" />
                <g class="shank">
                  <rect x="78.5" y="14" width="6" height="14" rx="2.5" fill="url(#legFar)" />
                  <circle cx="81.5" cy="15" r="2.2" fill="#0f172a" stroke="#22d3ee" stroke-width="1.1" />
                  <rect x="77" y="26" width="9" height="6" rx="2" fill="#334155" />
                </g>
              </g>
            </g>
            <g class="leg fore-far">
              <g class="thigh">
                <rect x="28" y="2" width="7" height="14" rx="3" fill="url(#legFar)" />
                <circle cx="31.5" cy="3.5" r="3" fill="#0f172a" stroke="#22d3ee" stroke-width="1.3" />
                <g class="shank">
                  <rect x="28.5" y="14" width="6" height="14" rx="2.5" fill="url(#legFar)" />
                  <circle cx="31.5" cy="15" r="2.2" fill="#0f172a" stroke="#22d3ee" stroke-width="1.1" />
                  <rect x="27" y="26" width="9" height="6" rx="2" fill="#334155" />
                </g>
              </g>
            </g>

            <!-- 近侧后腿 / 前腿 -->
            <g class="leg hind-near">
              <g class="thigh">
                <rect x="68" y="0" width="8" height="15" rx="3.5" fill="url(#legNear)" />
                <circle cx="72" cy="2.5" r="3.3" fill="#0f172a" stroke="#67e8f9" stroke-width="1.4" />
                <g class="shank">
                  <rect x="68.5" y="13" width="7" height="15" rx="3" fill="url(#legNear)" />
                  <circle cx="72" cy="14.5" r="2.4" fill="#0f172a" stroke="#67e8f9" stroke-width="1.2" />
                  <rect x="66.5" y="26" width="10" height="7" rx="2" fill="#1e293b" />
                </g>
              </g>
            </g>
            <g class="leg fore-near">
              <g class="thigh">
                <rect x="38" y="0" width="8" height="15" rx="3.5" fill="url(#legNear)" />
                <circle cx="42" cy="2.5" r="3.3" fill="#0f172a" stroke="#67e8f9" stroke-width="1.4" />
                <g class="shank">
                  <rect x="38.5" y="13" width="7" height="15" rx="3" fill="url(#legNear)" />
                  <circle cx="42" cy="14.5" r="2.4" fill="#0f172a" stroke="#67e8f9" stroke-width="1.2" />
                  <rect x="36.5" y="26" width="10" height="7" rx="2" fill="#1e293b" />
                </g>
              </g>
            </g>
          </svg>
        </div>
      </div>
      <span v-if="!chatOpen && showHint" class="bs-hint">碰到会停 · 点我问操作</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useTabsStore } from '@/stores/tabs'
import { answerQuestion, handbookSectionCount, quickChips } from './mascotFaq'
import horseUrl from '@/assets/horse-anime.png'

type Msg = { role: 'bot' | 'user'; text: string; path?: string; pathLabel?: string }

const SIZE_W = 108
const SIZE_H = 108
const PAD = 12
const SPEED = 0.85

const router = useRouter()
const tabs = useTabsStore()

const x = ref(0)
const y = ref(0)
/** 立绘朝左，向右跑需镜像 */
const facing = ref(-1)
const isWalking = ref(false)
const hovering = ref(false)
const chatOpen = ref(false)
const dragging = ref(false)
const showHint = ref(true)
const input = ref('')
const chips = quickChips()
const messages = ref<Msg[]>([
  {
    role: 'bot',
    text: `你好，我是景立创智能助手。已加载《系统操作手册》（${handbookSectionCount()} 节）。可问扫码入库、审核反审、全流程、领料、发货等。`,
  },
])
const msgBox = ref<HTMLElement | null>(null)

let raf = 0
let roamTimer = 0
let hintTimer = 0
let resumeTimer = 0
let targetX = 0
let targetY = 0
let dragDx = 0
let dragDy = 0
let moved = false
let ptrId: number | null = null

const frozen = computed(() => dragging.value || chatOpen.value || hovering.value)
const isRunning = computed(() => isWalking.value && !frozen.value)

const petStyle = computed(() => ({
  transform: `translate3d(${x.value}px, ${y.value}px, 0)`,
}))

const panelStyle = computed(() => {
  const left = Math.min(Math.max(8, x.value - 120), window.innerWidth - 328)
  const top = Math.max(8, y.value - 400)
  return { left: `${left}px`, top: `${top}px` }
})

function clampPos(nx: number, ny: number) {
  const maxX = Math.max(PAD, window.innerWidth - SIZE_W - PAD)
  const maxY = Math.max(PAD, window.innerHeight - SIZE_H - PAD)
  return {
    x: Math.min(Math.max(PAD, nx), maxX),
    y: Math.min(Math.max(PAD + 48, ny), maxY),
  }
}

function placeCorner() {
  const p = clampPos(window.innerWidth - SIZE_W - 24, window.innerHeight - SIZE_H - 28)
  x.value = p.x
  y.value = p.y
  targetX = p.x
  targetY = p.y
}

function pickTarget() {
  const maxX = Math.max(PAD, window.innerWidth - SIZE_W - PAD)
  const maxY = Math.max(PAD + 48, window.innerHeight - SIZE_H - PAD)
  const minX = 72
  const minY = 56
  const minDist = Math.min(220, Math.hypot(maxX - minX, maxY - minY) * 0.3)
  let bestX = x.value
  let bestY = y.value
  let bestD = -1
  for (let i = 0; i < 12; i++) {
    const nx = minX + Math.random() * Math.max(1, maxX - minX)
    const ny = minY + Math.random() * Math.max(1, maxY - minY)
    const d = Math.hypot(nx - x.value, ny - y.value)
    if (d > bestD) {
      bestD = d
      bestX = nx
      bestY = ny
    }
    if (d >= minDist) break
  }
  targetX = bestX
  targetY = bestY
}

function tick() {
  if (frozen.value) {
    isWalking.value = false
    raf = requestAnimationFrame(tick)
    return
  }
  const dx = targetX - x.value
  const dy = targetY - y.value
  const dist = Math.hypot(dx, dy)
  if (dist < 3) {
    if (isWalking.value) {
      isWalking.value = false
      x.value = targetX
      y.value = targetY
      scheduleRoam(1800 + Math.random() * 2200)
    }
  } else {
    isWalking.value = true
    const step = Math.min(SPEED, dist)
    x.value += (dx / dist) * step
    y.value += (dy / dist) * step
    if (Math.abs(dx) > 0.5) facing.value = dx >= 0 ? -1 : 1
  }
  raf = requestAnimationFrame(tick)
}

function scheduleRoam(delayMs?: number) {
  window.clearTimeout(roamTimer)
  const pause = delayMs ?? 1200 + Math.random() * 1800
  roamTimer = window.setTimeout(() => {
    if (!frozen.value) pickTarget()
  }, pause)
}

function onHoverEnter() {
  hovering.value = true
  isWalking.value = false
  window.clearTimeout(resumeTimer)
  targetX = x.value
  targetY = y.value
}

function onHoverLeave() {
  hovering.value = false
  if (chatOpen.value || dragging.value) return
  window.clearTimeout(resumeTimer)
  resumeTimer = window.setTimeout(() => {
    if (!frozen.value) scheduleRoam(400)
  }, 500)
}

function openChat() {
  chatOpen.value = true
  showHint.value = false
  isWalking.value = false
  targetX = x.value
  targetY = y.value
}

function closeChat() {
  chatOpen.value = false
  if (!hovering.value) scheduleRoam(800)
}

async function pushBot(text: string, path?: string, pathLabel?: string) {
  messages.value.push({ role: 'bot', text, path, pathLabel })
  await nextTick()
  if (msgBox.value) msgBox.value.scrollTop = msgBox.value.scrollHeight
}

async function ask(q: string) {
  const text = q.trim()
  if (!text) return
  messages.value.push({ role: 'user', text })
  input.value = ''
  await nextTick()
  if (msgBox.value) msgBox.value.scrollTop = msgBox.value.scrollHeight
  const { answer, hit } = answerQuestion(text)
  await pushBot(answer, hit?.path, hit?.pathLabel)
}

function onSubmit() {
  void ask(input.value)
}

function goPath(path: string, label?: string) {
  tabs.openTab(path, label || '页面')
  void router.push(path)
  closeChat()
}

function onPointerDown(e: PointerEvent) {
  if (e.button !== 0) return
  const el = e.currentTarget as HTMLElement
  dragging.value = true
  moved = false
  ptrId = e.pointerId
  el.setPointerCapture(e.pointerId)
  dragDx = e.clientX - x.value
  dragDy = e.clientY - y.value
  isWalking.value = false

  const onMove = (ev: PointerEvent) => {
    if (ptrId !== ev.pointerId) return
    const p = clampPos(ev.clientX - dragDx, ev.clientY - dragDy)
    if (Math.hypot(p.x - x.value, p.y - y.value) > 3) moved = true
    x.value = p.x
    y.value = p.y
    targetX = p.x
    targetY = p.y
  }
  const onUp = (ev: PointerEvent) => {
    if (ptrId !== ev.pointerId) return
    ptrId = null
    dragging.value = false
    el.releasePointerCapture(ev.pointerId)
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    window.removeEventListener('pointercancel', onUp)
    if (!moved) {
      if (chatOpen.value) closeChat()
      else openChat()
    } else if (!hovering.value && !chatOpen.value) {
      scheduleRoam(900)
    }
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', onUp)
}

function onResize() {
  const p = clampPos(x.value, y.value)
  x.value = p.x
  y.value = p.y
  targetX = p.x
  targetY = p.y
}

onMounted(() => {
  placeCorner()
  raf = requestAnimationFrame(tick)
  scheduleRoam(600)
  window.addEventListener('resize', onResize)
  hintTimer = window.setTimeout(() => {
    showHint.value = false
  }, 14000)
})

onUnmounted(() => {
  cancelAnimationFrame(raf)
  window.clearTimeout(roamTimer)
  window.clearTimeout(hintTimer)
  window.clearTimeout(resumeTimer)
  window.removeEventListener('resize', onResize)
})
</script>

<style scoped>
.bs-pet {
  position: fixed;
  left: 0;
  top: 0;
  width: 108px;
  height: 108px;
  z-index: 4800;
  cursor: grab;
  touch-action: none;
  user-select: none;
  will-change: transform;
  filter: drop-shadow(0 10px 14px rgba(8, 145, 178, 0.28));
}
.bs-pet:active {
  cursor: grabbing;
}
.bs-figure {
  position: relative;
  width: 108px;
  height: 108px;
  transform-origin: center bottom;
}
.bs-shadow {
  position: absolute;
  left: 18px;
  bottom: 2px;
  width: 72px;
  height: 12px;
  border-radius: 50%;
  background: rgba(15, 23, 42, 0.16);
  z-index: 0;
  pointer-events: none;
}
.bs-img {
  position: relative;
  z-index: 1;
  display: block;
  width: 108px;
  height: 108px;
  object-fit: contain;
  object-position: center bottom;
  pointer-events: none;
  user-select: none;
  background: transparent;
}
.bs-img.idle {
  height: 104px;
}

.bs-run {
  position: absolute;
  inset: 0;
  z-index: 1;
}
.bs-body-clip {
  position: absolute;
  left: 0;
  top: 0;
  width: 108px;
  height: 72px;
  overflow: hidden;
}
.bs-img.run {
  width: 108px;
  height: 108px;
  margin-top: -2px;
  object-position: center top;
}
.bs-legs {
  position: absolute;
  left: 0;
  bottom: 0;
  width: 108px;
  height: 40px;
  overflow: visible;
  z-index: 2;
}

/* —— 四蹄对角奔驰：髋 + 膝分层旋转 —— */
.leg .thigh {
  transform-box: fill-box;
  transform-origin: 50% 10%;
}
.leg .shank {
  transform-box: fill-box;
  transform-origin: 50% 8%;
}

.bs-pet.running .fore-near .thigh {
  animation: hip-fore 0.64s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite;
}
.bs-pet.running .fore-near .shank {
  animation: knee-fore 0.64s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite;
}
.bs-pet.running .hind-far .thigh {
  animation: hip-hind 0.64s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite;
}
.bs-pet.running .hind-far .shank {
  animation: knee-hind 0.64s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite;
}

.bs-pet.running .fore-far .thigh {
  animation: hip-fore 0.64s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite;
  animation-delay: -0.32s;
}
.bs-pet.running .fore-far .shank {
  animation: knee-fore 0.64s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite;
  animation-delay: -0.32s;
}
.bs-pet.running .hind-near .thigh {
  animation: hip-hind 0.64s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite;
  animation-delay: -0.32s;
}
.bs-pet.running .hind-near .shank {
  animation: knee-hind 0.64s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite;
  animation-delay: -0.32s;
}

.bs-pet.running .bs-body-clip {
  animation: body-bob 0.64s ease-in-out infinite;
}
.bs-pet.running .bs-shadow {
  animation: shadow-pulse 0.64s ease-in-out infinite;
}
.bs-pet.paused .thigh,
.bs-pet.paused .shank,
.bs-pet.paused .bs-body-clip,
.bs-pet.paused .bs-shadow {
  animation: none;
}

.bs-hint {
  position: absolute;
  right: 112px;
  top: 24px;
  white-space: nowrap;
  background: #0f172a;
  color: #f8fafc;
  font-size: 12px;
  padding: 6px 10px;
  border-radius: 8px;
  pointer-events: none;
  opacity: 0.92;
}
.bs-hint::after {
  content: '';
  position: absolute;
  right: -5px;
  top: 50%;
  margin-top: -5px;
  border: 5px solid transparent;
  border-left-color: #0f172a;
}

.bs-panel {
  position: fixed;
  width: 320px;
  max-height: min(420px, calc(100vh - 24px));
  display: flex;
  flex-direction: column;
  z-index: 4810;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  box-shadow: 0 18px 48px rgba(15, 23, 42, 0.22);
  overflow: hidden;
}
.bs-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
  background: linear-gradient(120deg, #0e7490, #0891b2 55%, #155e75);
  color: #fff;
}
.bs-panel-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 600;
}
.bs-panel-title small {
  font-weight: 400;
  opacity: 0.85;
  font-size: 12px;
}
.bs-panel-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #67e8f9;
  box-shadow: 0 0 0 3px rgba(103, 232, 249, 0.28);
}
.bs-icon-btn {
  border: 0;
  background: transparent;
  color: #fff;
  font-size: 20px;
  line-height: 1;
  cursor: pointer;
  padding: 0 4px;
}
.bs-messages {
  flex: 1;
  overflow: auto;
  padding: 12px;
  background: #f0f9ff;
  min-height: 160px;
  max-height: 220px;
}
.bs-msg {
  margin-bottom: 10px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
}
.bs-msg.user {
  align-items: flex-end;
}
.bs-bubble {
  max-width: 92%;
  padding: 8px 10px;
  border-radius: 10px;
  font-size: 13px;
  line-height: 1.45;
  color: #0f172a;
  background: #fff;
  border: 1px solid #e2e8f0;
  white-space: pre-wrap;
}
.bs-msg.user .bs-bubble {
  background: #cffafe;
  border-color: #67e8f9;
}
.bs-goto {
  border: 0;
  background: transparent;
  color: #0e7490;
  font-size: 12px;
  cursor: pointer;
  padding: 0 2px;
}
.bs-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 8px 10px 0;
  background: #fff;
}
.bs-chip {
  border: 1px solid #cbd5e1;
  background: #f1f5f9;
  color: #334155;
  font-size: 11px;
  padding: 4px 8px;
  border-radius: 999px;
  cursor: pointer;
}
.bs-chip:hover {
  border-color: #22d3ee;
  color: #0e7490;
}
.bs-input-row {
  display: flex;
  gap: 8px;
  padding: 10px;
  background: #fff;
  border-top: 1px solid #e2e8f0;
}
.bs-input {
  flex: 1;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 13px;
  outline: none;
}
.bs-input:focus {
  border-color: #22d3ee;
}
.bs-send {
  border: 0;
  background: #0891b2;
  color: #fff;
  border-radius: 8px;
  padding: 0 14px;
  font-size: 13px;
  cursor: pointer;
}
.bs-send:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

/* 前腿：向前迈 → 落地 → 收回 */
@keyframes hip-fore {
  0% {
    transform: rotate(-28deg);
  }
  30% {
    transform: rotate(18deg);
  }
  55% {
    transform: rotate(26deg);
  }
  80% {
    transform: rotate(-8deg);
  }
  100% {
    transform: rotate(-28deg);
  }
}
@keyframes knee-fore {
  0% {
    transform: rotate(8deg);
  }
  30% {
    transform: rotate(-22deg);
  }
  55% {
    transform: rotate(4deg);
  }
  80% {
    transform: rotate(28deg);
  }
  100% {
    transform: rotate(8deg);
  }
}
/* 后腿：蹬地 → 收腿 → 前伸（与前腿对角） */
@keyframes hip-hind {
  0% {
    transform: rotate(22deg);
  }
  30% {
    transform: rotate(-18deg);
  }
  55% {
    transform: rotate(-26deg);
  }
  80% {
    transform: rotate(10deg);
  }
  100% {
    transform: rotate(22deg);
  }
}
@keyframes knee-hind {
  0% {
    transform: rotate(-6deg);
  }
  30% {
    transform: rotate(24deg);
  }
  55% {
    transform: rotate(4deg);
  }
  80% {
    transform: rotate(-20deg);
  }
  100% {
    transform: rotate(-6deg);
  }
}
@keyframes body-bob {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-2px);
  }
}
@keyframes shadow-pulse {
  0%,
  100% {
    transform: scaleX(1);
    opacity: 0.16;
  }
  50% {
    transform: scaleX(0.8);
    opacity: 0.08;
  }
}

@media (max-width: 860px) {
  .bs-panel {
    width: min(320px, calc(100vw - 16px));
  }
  .bs-hint {
    display: none;
  }
}
</style>
