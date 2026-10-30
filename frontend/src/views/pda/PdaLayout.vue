<template>
  <div class="pda-shell">
    <main class="pda-main">
      <router-view v-slot="{ Component }">
        <Suspense>
          <component :is="Component" />
          <template #fallback>
            <div class="pda-loading">加载中…</div>
          </template>
        </Suspense>
      </router-view>
    </main>
  </div>
</template>

<script setup lang="ts">
</script>

<style scoped>
.pda-shell {
  min-height: 100vh;
  min-height: 100dvh;
  background: #f1f5f9;
  color: #0f172a;
}
.pda-main {
  min-height: 100vh;
  min-height: 100dvh;
}
.pda-loading {
  padding: 48px 16px;
  text-align: center;
  color: #64748b;
  font-size: 15px;
}
</style>
