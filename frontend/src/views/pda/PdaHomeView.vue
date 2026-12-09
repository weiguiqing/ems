<template>
  <div class="pda-home">
    <header class="head">
      <h1>景立创 PDA</h1>
      <p>海康 MV-IDP5114 · 扫码作业</p>
    </header>

    <div v-if="isLoopback" class="warn">
      当前地址是本机回环（{{ origin }}），PDA 上会打不开或白屏。请用电脑局域网地址打开，例如
      <strong>http://电脑IP:8888/pda</strong>
    </div>
    <div v-else class="url-box">
      <span class="lbl">本机打开地址</span>
      <code>{{ origin }}/pda</code>
    </div>

    <section class="sec">
      <h2 class="sec-title">工序人工扫码</h2>
      <p class="sec-note">AOI / ICT / ATE 由机台自动抓取，不在此扫。</p>
      <nav class="tiles">
        <button
          v-for="(st, i) in manualStations"
          :key="st.code"
          type="button"
          class="tile"
          :class="i === 0 ? 'primary' : 'ghost'"
          @click="goStation(st.code)"
        >
          <strong>{{ st.label }}扫码</strong>
          <span>{{ st.desc }}</span>
        </button>
      </nav>
    </section>

    <section class="sec">
      <h2 class="sec-title">仓储</h2>
      <nav class="tiles">
        <button type="button" class="tile ghost" @click="goInbound">
          <strong>物料入库</strong>
          <span>选客户 → 扫物料 → 绑包装码 → 提交待审</span>
        </button>
        <button type="button" class="tile primary" @click="goOutboundBatch">
          <strong>扫箱出库</strong>
          <span>扫箱号 → 锁定订单 → 自动批次号 → 连扫箱入批</span>
        </button>
        <button type="button" class="tile ghost" @click="goPcInbound">
          <strong>电脑端入库汇合</strong>
          <span>审核 / 打印标签请用电脑浏览器</span>
        </button>
      </nav>
    </section>

    <p class="tip">
      Chrome 打开本页；扫码工具输出选「模拟键盘」。标签打印需先安装并启动「EMS打印桥」，再配对芝柯 CC3。勿使用 127.0.0.1 访问 EMS。
    </p>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { PDA_MANUAL_STATIONS, type PdaStation } from './pdaSession'

const router = useRouter()
const origin = computed(() => window.location.origin)
const isLoopback = computed(() => {
  const h = window.location.hostname
  return h === '127.0.0.1' || h === 'localhost' || h === '::1'
})
const manualStations = PDA_MANUAL_STATIONS

function goStation(code: PdaStation) {
  void router.push({ name: 'pda-order-pick', query: { station: code } })
}

function goInbound() {
  void router.push('/pda/inbound')
}

function goOutboundBatch() {
  void router.push({ name: 'pda-outbound-batch' })
}

function goPcInbound() {
  void router.push('/warehouse/material-inbounds')
}
</script>

<style scoped>
.pda-home {
  max-width: 480px;
  margin: 0 auto;
  padding: 20px 16px 32px;
}
.head h1 {
  margin: 0;
  font-size: 22px;
}
.head p {
  margin: 6px 0 0;
  color: #64748b;
  font-size: 13px;
}
.warn {
  margin-top: 14px;
  padding: 12px;
  border-radius: 10px;
  background: #fef2f2;
  color: #991b1b;
  font-size: 13px;
  line-height: 1.45;
}
.url-box {
  margin-top: 14px;
  padding: 10px 12px;
  border-radius: 10px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
}
.url-box .lbl {
  display: block;
  font-size: 12px;
  color: #64748b;
  margin-bottom: 4px;
}
.url-box code {
  font-size: 13px;
  word-break: break-all;
  color: #1e40af;
}
.sec {
  margin-top: 18px;
}
.sec-title {
  margin: 0 0 4px;
  font-size: 15px;
  font-weight: 700;
  color: #0f172a;
}
.sec-note {
  margin: 0 0 10px;
  font-size: 12px;
  color: #64748b;
}
.tiles {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.tile {
  text-align: left;
  border: 0;
  border-radius: 14px;
  padding: 16px 14px;
  cursor: pointer;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
}
.tile.primary {
  background: #1d4ed8;
  color: #fff;
}
.tile.ghost {
  background: #fff;
  color: #0f172a;
  border: 1px solid #e2e8f0;
}
.tile strong {
  display: block;
  font-size: 17px;
  margin-bottom: 4px;
}
.tile span {
  display: block;
  font-size: 12px;
  opacity: 0.9;
  line-height: 1.4;
}
.tip {
  margin-top: 18px;
  font-size: 12px;
  color: #64748b;
  line-height: 1.5;
}
</style>
