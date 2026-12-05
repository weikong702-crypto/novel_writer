<template>
    <div class="settings-page">
        <div class="page-header">
            <el-button :icon="ArrowLeft" @click="router.push('/novels')">返回小说列表</el-button>
            <h1>设置</h1>
        </div>

        <!-- 本地模型 -->
        <el-card shadow="never" class="box-card">
            <template #header>
                <div class="card-header">
                    <span>本地模型（Ollama）</span>
                    <div>
                        <el-button size="small" :loading="unloadingModels" @click="unloadLocalModels">
                            释放显存（降温）
                        </el-button>
                        <el-button size="small" :icon="Refresh" :loading="loadingModels" @click="loadLocalModels">
                            刷新
                        </el-button>
                    </div>
                </div>
            </template>
            <el-table :data="localModels" v-loading="loadingModels" size="small">
                <el-table-column prop="name" label="模型" min-width="240">
                    <template #default="{ row }">
                        <span>{{ row.name }}</span>
                        <el-tag v-if="row.name === userSettings.localModel" size="small" type="success"
                            class="default-tag">
                            默认
                        </el-tag>
                    </template>
                </el-table-column>
                <el-table-column label="状态" width="200">
                    <template #default="{ row }">
                        <span v-if="row.testing" class="testing">测试中…</span>
                        <span v-else-if="row.testResult" :class="row.testOk ? 'ok' : 'fail'">{{ row.testResult }}</span>
                        <span v-else class="testing">未测试</span>
                    </template>
                </el-table-column>
                <el-table-column label="操作" width="200">
                    <template #default="{ row }">
                        <el-button size="small" :loading="row.testing" @click="testLocal(row)">测试</el-button>
                        <el-button size="small" type="primary" plain @click="setDefault(row)">设为默认</el-button>
                    </template>
                </el-table-column>
                <template #empty>
                    <el-empty description="未检测到本地模型，请确认 Ollama 已启动" :image-size="60" />
                </template>
            </el-table>
        </el-card>

        <!-- 远程 API -->
        <el-card shadow="never" class="box-card">
            <template #header>
                <div class="card-header">
                    <span>远程 API 配置</span>
                    <div>
                        <el-button size="small" :icon="Refresh" :loading="loadingRemote" @click="loadRemote">刷新</el-button>
                        <el-button size="small" type="primary" @click="openCreate">新增配置</el-button>
                    </div>
                </div>
            </template>
            <el-table :data="remoteConfigs" v-loading="loadingRemote" size="small">
                <el-table-column prop="name" label="名称" width="150" />
                <el-table-column prop="api_base" label="API 地址" min-width="220" show-overflow-tooltip />
                <el-table-column prop="model" label="模型" width="180" show-overflow-tooltip />
                <el-table-column prop="provider" label="协议" width="90" align="center" />
                <el-table-column label="状态" width="90" align="center">
                    <template #default="{ row }">
                        <el-tag size="small" :type="row.is_active ? 'success' : 'info'">
                            {{ row.is_active ? '已激活' : '未激活' }}
                        </el-tag>
                    </template>
                </el-table-column>
                <el-table-column label="操作" width="220" fixed="right">
                    <template #default="{ row }">
                        <el-button size="small" :disabled="row.is_active" @click="handleActivate(row)">激活</el-button>
                        <el-button size="small" type="primary" plain @click="openEdit(row)">编辑</el-button>
                        <el-button size="small" type="danger" plain @click="handleDelete(row)">删除</el-button>
                    </template>
                </el-table-column>
                <template #empty>
                    <el-empty description="暂无远程 API 配置" :image-size="60" />
                </template>
            </el-table>
        </el-card>

        <!-- 其他 -->
        <el-card shadow="never" class="box-card">
            <template #header><span>数据与工具</span></template>
            <div class="tool-row">
                <div>
                    <div class="tool-title">手动备份</div>
                    <div class="tool-desc">立即备份数据库文件，返回备份路径。</div>
                </div>
                <el-button :loading="backingUp" @click="handleBackup">立即备份</el-button>
            </div>
        </el-card>

        <!-- 远程配置表单 -->
        <el-dialog v-model="configDialog" :title="editingId ? '编辑远程 API' : '新增远程 API'" width="600px"
            :close-on-click-modal="false">
            <el-form :model="configForm" label-width="100px">
                <el-form-item label="配置名称" required>
                    <el-input v-model="configForm.name" placeholder="例如：DeepSeek 官方" />
                </el-form-item>
                <el-form-item label="API 地址" required>
                    <el-input v-model="configForm.api_base" placeholder="https://api.deepseek.com/v1" />
                </el-form-item>
                <el-form-item label="API Key" :required="!editingId">
                    <el-input v-model="configForm.api_key" type="password" show-password
                        :placeholder="editingId ? '留空则保留原 Key' : 'sk-...'" />
                </el-form-item>
                <el-form-item label="模型名称" required>
                    <div class="model-row">
                        <el-input v-model="configForm.model" placeholder="例如：deepseek-chat" />
                        <el-button :loading="fetchingModels" @click="handleFetchModels">拉取模型</el-button>
                    </div>
                </el-form-item>
                <el-form-item v-if="fetchedModels.length" label="可用模型">
                    <el-select v-model="configForm.model" filterable style="width: 100%">
                        <el-option v-for="m in fetchedModels" :key="m" :label="m" :value="m" />
                    </el-select>
                </el-form-item>
                <el-form-item label="协议">
                    <el-select v-model="configForm.provider" style="width: 100%">
                        <el-option label="OpenAI 兼容" value="openai" />
                    </el-select>
                </el-form-item>
                <el-form-item label="最大 Token">
                    <el-input-number v-model="configForm.max_tokens" :min="1" :max="200000" :step="1024"
                        style="width: 200px" />
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="configDialog = false">取消</el-button>
                <el-button type="primary" :loading="saving" @click="handleSaveConfig">保存</el-button>
            </template>
        </el-dialog>
    </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, Refresh } from '@element-plus/icons-vue'
import { aiApi } from '@/api/ai'
import { remoteApiApi } from '@/api/remoteApi'
import { chapterApi } from '@/api/chapter'
import { useUserSettings } from '@/stores/userSettings'

const router = useRouter()
const userSettings = useUserSettings()

const loadingModels = ref(false)
const unloadingModels = ref(false)
const localModels = ref([])

const loadingRemote = ref(false)
const remoteConfigs = ref([])

const configDialog = ref(false)
const editingId = ref(null)
const saving = ref(false)
const fetchingModels = ref(false)
const fetchedModels = ref([])
const configForm = ref({
    name: '',
    api_base: '',
    api_key: '',
    model: '',
    provider: 'openai',
    max_tokens: 4096
})

const backingUp = ref(false)

async function loadLocalModels() {
    loadingModels.value = true
    try {
        const models = await aiApi.getLocalModels()
        localModels.value = (Array.isArray(models) ? models : []).map((name) => ({
            name,
            testing: false,
            testResult: '',
            testOk: false
        }))
    } catch (e) {
        // 拦截器已提示
    } finally {
        loadingModels.value = false
    }
}

async function unloadLocalModels() {
    unloadingModels.value = true
    try {
        await aiApi.unloadModels()
        ElMessage.success('已卸载本地模型，显存与温度会立即回落')
    } catch (e) {
        // 拦截器已提示
    } finally {
        unloadingModels.value = false
    }
}

async function testLocal(row) {
    row.testing = true
    try {
        const ms = await aiApi.testModel(row.name)
        row.testOk = true
        row.testResult = typeof ms === 'number' ? `可用（${ms} ms）` : '可用'
    } catch (e) {
        row.testOk = false
        row.testResult = '不可用'
    } finally {
        row.testing = false
    }
}

function setDefault(row) {
    userSettings.localModel = row.name
    userSettings.useRemote = false
    userSettings.remoteConfigId = null
    ElMessage.success(`已将 ${row.name} 设为默认本地模型`)
}

async function loadRemote() {
    loadingRemote.value = true
    try {
        remoteConfigs.value = await remoteApiApi.list()
    } catch (e) {
        // 拦截器已提示
    } finally {
        loadingRemote.value = false
    }
}

function openCreate() {
    editingId.value = null
    fetchedModels.value = []
    configForm.value = {
        name: '',
        api_base: '',
        api_key: '',
        model: '',
        provider: 'openai',
        max_tokens: 4096
    }
    configDialog.value = true
}

function openEdit(row) {
    editingId.value = row.id
    fetchedModels.value = []
    configForm.value = {
        name: row.name || '',
        api_base: row.api_base || '',
        api_key: '',
        model: row.model || '',
        provider: row.provider || 'openai',
        max_tokens: row.max_tokens || 4096
    }
    configDialog.value = true
}

async function handleFetchModels() {
    if (!configForm.value.api_base.trim()) {
        ElMessage.warning('请先填写 API 地址')
        return
    }
    fetchingModels.value = true
    try {
        const models = await remoteApiApi.fetchModels(
            configForm.value.api_base.trim(),
            configForm.value.api_key.trim() || null
        )
        fetchedModels.value = Array.isArray(models) ? models : []
        if (!fetchedModels.value.length) {
            ElMessage.warning('未拉取到模型，请检查地址或 Key')
        }
    } catch (e) {
        // 拦截器已提示
    } finally {
        fetchingModels.value = false
    }
}

async function handleSaveConfig() {
    const form = configForm.value
    if (!form.name.trim() || !form.api_base.trim() || !form.model.trim()) {
        ElMessage.warning('名称、API 地址、模型名称不能为空')
        return
    }
    if (!editingId.value && !form.api_key.trim()) {
        ElMessage.warning('新增配置必须填写 API Key')
        return
    }
    saving.value = true
    try {
        const payload = { ...form }
        if (editingId.value && !payload.api_key.trim()) delete payload.api_key
        if (editingId.value) {
            await remoteApiApi.update(editingId.value, payload)
            ElMessage.success('配置已更新')
        } else {
            await remoteApiApi.create(payload)
            ElMessage.success('配置已创建')
        }
        configDialog.value = false
        await loadRemote()
    } catch (e) {
        // 拦截器已提示
    } finally {
        saving.value = false
    }
}

async function handleActivate(row) {
    try {
        await remoteApiApi.update(row.id, { is_active: true })
        ElMessage.success('已激活')
        await loadRemote()
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleDelete(row) {
    try {
        await ElMessageBox.confirm(`确定删除配置「${row.name}」？`, '删除配置', {
            type: 'warning',
            confirmButtonText: '删除',
            cancelButtonText: '取消'
        })
    } catch {
        return
    }
    try {
        await remoteApiApi.remove(row.id)
        ElMessage.success('删除成功')
        await loadRemote()
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleBackup() {
    backingUp.value = true
    try {
        const result = await chapterApi.backup()
        ElMessage.success(`备份成功：${result?.filepath || '已完成'}`)
    } catch (e) {
        // 拦截器已提示
    } finally {
        backingUp.value = false
    }
}

onMounted(() => {
    loadLocalModels()
    loadRemote()
})
</script>

<style scoped>
.settings-page {
    padding: 24px;
    background-color: #f0f2f5;
    min-height: calc(100vh - 56px);
}

.page-header {
    display: flex;
    align-items: center;
    gap: 16px;
    margin-bottom: 20px;
}

.page-header h1 {
    margin: 0;
    font-size: 22px;
}

.box-card {
    margin-bottom: 16px;
    background: #fff;
}

.card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-weight: bold;
    gap: 8px;
}

.default-tag {
    margin-left: 8px;
}

.testing {
    color: #909399;
    font-size: 12px;
}

.ok {
    color: #67c23a;
    font-size: 12px;
}

.fail {
    color: #f56c6c;
    font-size: 12px;
}

.tool-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
}

.tool-title {
    font-size: 14px;
    color: #303133;
}

.tool-desc {
    margin-top: 4px;
    font-size: 12px;
    color: #909399;
}

.model-row {
    display: flex;
    gap: 8px;
    width: 100%;
}
</style>
