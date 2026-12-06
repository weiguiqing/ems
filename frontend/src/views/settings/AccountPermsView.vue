<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">账号权限</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            人先跟角色走。这里可对单个账号加减界面动作（查看 / 新增 / 修改 / 删除 / 审核 / 反审核 / 导出）。「恢复跟角色」取消单独开权。
          </p>
        </div>
        <el-button :loading="loading" @click="load">刷新</el-button>
      </div>
      <div class="erp-page-body acct-layout">
        <el-table
          v-loading="loading"
          :data="users"
          border
          stripe
          size="small"
          height="100%"
          highlight-current-row
          @current-change="onPick"
        >
          <el-table-column prop="username" label="账号" min-width="140" />
          <el-table-column prop="display_name" label="姓名" min-width="120" show-overflow-tooltip />
          <el-table-column prop="role" label="角色" width="100" />
          <el-table-column label="来源" width="88">
            <template #default="{ row }">
              <el-tag :type="row.mode === 'custom' ? 'warning' : 'success'" size="small">
                {{ row.mode === 'custom' ? '账号单独' : '跟角色' }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
        <div class="acct-right">
          <template v-if="current">
            <div class="acct-head">
              <strong>{{ current.display_name || current.username }}</strong>
              <span class="muted">角色 {{ current.role || '—' }}</span>
              <el-button v-if="canWrite" size="small" :loading="saving" @click="onSave">保存此账号</el-button>
              <el-button v-if="canWrite" size="small" @click="onReset">恢复跟角色</el-button>
            </div>
            <ActionMatrix v-model="draft" :disabled="!canWrite" />
          </template>
          <el-empty v-else description="点左侧账号，编辑该账号的界面权限" />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { usePageReload } from '@/composables/usePageReload'
import { usePerms } from '@/composables/usePerms'
import ActionMatrix from '@/components/org/ActionMatrix.vue'
import { fetchAccountPerms, patchAccountPerms, resetAccountPerms, type AccountPermUser } from '@/api/org'

const { can } = usePerms()
const canWrite = computed(() => can('settings-account-perms', 'edit') || can('org-roles', 'edit'))
const loading = ref(false)
const saving = ref(false)
const users = ref<AccountPermUser[]>([])
const current = ref<AccountPermUser | null>(null)
const draft = ref<Record<string, string[]>>({})

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const data = await fetchAccountPerms()
    users.value = data.users || []
    if (current.value) {
      const hit = users.value.find((u) => u.id === current.value!.id)
      if (hit) onPick(hit)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function onPick(row: AccountPermUser | null) {
  current.value = row
  draft.value = { ...(row?.actions || {}) }
}

async function onSave() {
  if (!current.value) return
  saving.value = true
  try {
    const out = await patchAccountPerms(current.value.id, draft.value)
    ElMessage.success('已按此账号单独保存，下次登录生效')
    current.value = { ...current.value, ...out, actions: draft.value, mode: 'custom' }
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onReset() {
  if (!current.value) return
  try {
    await ElMessageBox.confirm('恢复后此账号只跟角色权限，不再单独加减。', '恢复跟角色')
    await resetAccountPerms(current.value.id)
    ElMessage.success('已恢复跟角色')
    await load()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e instanceof Error ? e.message : '操作失败')
  }
}

usePageReload(load)
</script>

<style scoped>
.acct-layout {
  display: grid;
  grid-template-columns: 420px 1fr;
  gap: 12px;
  min-height: 0;
  height: 100%;
}
.acct-right {
  min-width: 0;
}
.acct-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}
.muted {
  color: var(--erp-text-muted);
  font-size: 13px;
}
</style>
