<template>
  <div class="login-page">
    <aside class="brand-panel">
      <div class="brand-inner">
        <img class="brand-logo" :src="logoFullUrl" alt="景立创" />
        <div class="brand-en">HUIZHOU JINGLICHUANG</div>
        <h1 class="brand-company">惠州市景立创科技有限公司</h1>
        <div class="brand-system">AI-EMS 生产管理系统</div>
        <p class="brand-slogan">订单 · 工程 · 品质 · 仓储，一站式贯通产线</p>
      </div>
    </aside>

    <section class="form-panel">
      <div class="form-inner">
        <h2 class="login-heading">登录系统</h2>
        <el-form class="login-form" @submit.prevent="onSubmit">
          <el-form-item>
            <el-input
              v-model="username"
              placeholder="登录账号"
              autocomplete="username"
              size="large"
            />
          </el-form-item>
          <el-form-item>
            <el-input
              v-model="password"
              type="password"
              placeholder="登录密码"
              autocomplete="current-password"
              size="large"
              show-password
              @keyup.enter="onSubmit"
            />
          </el-form-item>
          <el-button
            type="primary"
            size="large"
            class="login-btn"
            :loading="loading"
            @click="onSubmit"
          >
            登录
          </el-button>
          <p v-if="error" class="login-error">{{ error }}</p>
        </el-form>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { defaultHomePath } from '@/auth/access'
import { useAuthStore } from '@/stores/auth'
import { ApiError } from '@/api/http'
import logoFullUrl from '@/assets/logo-full.png'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const username = ref('')
const password = ref('')
const loading = ref(false)
const error = ref('')

onMounted(async () => {
  if (auth.token && (await auth.checkStatus())) {
    router.replace((route.query.redirect as string) || defaultHomePath(auth.user))
  }
})

async function onSubmit() {
  if (loading.value) return
  error.value = ''
  if (!username.value.trim() || !password.value) {
    error.value = '请输入账号和密码'
    ElMessage.warning(error.value)
    return
  }
  loading.value = true
  try {
    const data = await auth.login(username.value.trim(), password.value)
    password.value = ''
    if (data.must_change_password) {
      ElMessage.warning('首次登录，请先修改密码')
      await router.replace('/change-password')
      return
    }
    const redirect = (route.query.redirect as string) || defaultHomePath(auth.user)
    ElMessage.success('登录成功')
    await router.replace(redirect || '/home')
  } catch (e) {
    if (e instanceof ApiError) {
      error.value = e.status === 401 ? '账号或密码错误（账号区分大小写，如 WGQ）' : e.message
    } else {
      error.value = e instanceof Error ? e.message : '无法连接服务器，请确认后台服务已启动'
    }
    ElMessage.error(error.value)
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  width: 100%;
  display: grid;
  grid-template-columns: minmax(0, 1.85fr) minmax(320px, 1fr);
  place-items: stretch;
  background: #fff;
}

.brand-panel {
  min-height: 100vh;
  width: 100%;
  align-self: stretch;
  justify-self: stretch;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 64px 56px;
  background:
    linear-gradient(rgba(148, 163, 184, 0.08) 1px, transparent 1px),
    linear-gradient(90deg, rgba(148, 163, 184, 0.08) 1px, transparent 1px),
    radial-gradient(ellipse 78% 68% at 10% 6%, rgba(147, 180, 255, 0.52), transparent 58%),
    linear-gradient(155deg, #e4efff 0%, #f3f8ff 48%, #ffffff 100%);
  background-size:
    44px 44px,
    44px 44px,
    auto,
    auto;
}

.brand-inner {
  width: min(560px, 82%);
  text-align: center;
}

.brand-logo {
  width: 128px;
  height: auto;
  object-fit: contain;
  margin: 0 auto 26px;
  display: block;
  background: transparent;
  border: 0;
  border-radius: 0;
  box-shadow: none;
}

.brand-en {
  font-size: 14px;
  letter-spacing: 0.2em;
  color: #3b82f6;
  font-weight: 600;
  margin-bottom: 18px;
}

.brand-company {
  margin: 0;
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", "SimSun", serif;
  font-size: 36px;
  font-weight: 700;
  color: #111827;
  letter-spacing: 0.06em;
  line-height: 1.4;
}

.brand-system {
  margin-top: 20px;
  font-size: 22px;
  font-weight: 650;
  color: #111827;
  letter-spacing: 0.02em;
}

.brand-slogan {
  margin: 28px 0 0;
  font-size: 15px;
  color: #94a3b8;
  line-height: 1.7;
  letter-spacing: 0.02em;
}

.form-panel {
  min-height: 100vh;
  width: 100%;
  align-self: stretch;
  justify-self: stretch;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 56px 48px;
  background: #fff;
}

.form-inner {
  width: min(340px, 100%);
}

.login-heading {
  margin: 0 0 30px;
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", "SimSun", serif;
  font-size: 30px;
  font-weight: 700;
  color: #111827;
  letter-spacing: 0.08em;
}

.login-form :deep(.el-form-item) {
  margin-bottom: 18px;
}

.login-form :deep(.el-input__wrapper) {
  border-radius: 8px;
  box-shadow: 0 0 0 1px #e5e7eb inset;
  padding: 4px 14px;
  min-height: 46px;
}

.login-form :deep(.el-input__wrapper.is-focus) {
  box-shadow: 0 0 0 1px #2d6aec inset;
}

.login-btn {
  width: 100%;
  margin-top: 6px;
  height: 46px;
  border-radius: 8px;
  font-size: 16px;
  letter-spacing: 0.2em;
  background: #2d6aec;
  border-color: #2d6aec;
}

.login-btn:hover,
.login-btn:focus {
  background: #1f56d4;
  border-color: #1f56d4;
}

.login-error {
  color: #dc2626;
  font-size: 13px;
  margin: 14px 0 0;
  text-align: center;
}

@media (max-width: 900px) {
  .login-page {
    grid-template-columns: 1fr;
  }

  .brand-panel {
    min-height: 40vh;
    padding: 40px 24px 28px;
  }

  .form-panel {
    padding: 28px 24px 48px;
  }

  .brand-logo {
    width: 104px;
  }

  .brand-company {
    font-size: 28px;
  }

  .brand-system {
    font-size: 18px;
  }

  .login-heading {
    font-size: 26px;
  }
}
</style>
