<!-- src/components/ModelSelector.vue -->
<template>
    <div class="model-selector">
        <el-select v-model="selectedModel" :placeholder="loading ? '加载模型中...' : '选择模型'" filterable clearable
            @change="handleChange" :loading="loading" style="width: 240px;">
            <el-option-group label="本地模型（Ollama）">
                <el-option v-for="m in localModels" :key="'local-' + m" :label="m" :value="'local:' + m" />
            </el-option-group>
            <el-option-group label="远程 API 模型">
                <el-option v-for="m in remoteModels" :key="'remote-' + m" :label="m" :value="'remote:' + m" />
            </el-option-group>
        </el-select>
    </div>
</template>

<script setup>
import { ref, onMounted, watch } from 'vue'
import { aiApi } from '@/api/ai'
import { remoteApiApi } from '@/api/remoteApi'
import { useUserSettings } from '@/stores/userSettings'
import { ElMessage } from 'element-plus'

const userSettings = useUserSettings()

const loading = ref(false)
const localModels = ref([])
const remoteModels = ref([])
const selectedModel = ref('')

// 初始化：从 store 恢复上次选择的模型
onMounted(async () => {
    await loadModels()
    // 恢复上次选择
    if (userSettings.useRemote && userSettings.remoteConfigId) {
        // 远程模型无法直接恢复模型名，需要根据 configId 查找
        // 简化处理：清空选择，让用户重新选
    } else if (userSettings.localModel) {
        selectedModel.value = 'local:' + userSettings.localModel
    }
})

// 加载本地和远程模型列表
async function loadModels() {
    loading.value = true
    try {
        // 并行加载
        const [local, remote] = await Promise.all([
            aiApi.getLocalModels().catch(() => []),
            remoteApiApi.fetchModels().catch(() => [])
        ])
        localModels.value = Array.isArray(local) ? local : []
        remoteModels.value = Array.isArray(remote) ? remote : []
    } catch (e) {
        // 错误已在拦截器处理
    } finally {
        loading.value = false
    }
}

function handleChange(val) {
    if (!val) {
        userSettings.localModel = ''
        userSettings.useRemote = false
        userSettings.remoteConfigId = null
        return
    }
    const colonIdx = val.indexOf(':')
    const type = val.slice(0, colonIdx)
    const modelName = val.slice(colonIdx + 1)
    if (type === 'local') {
        userSettings.localModel = modelName
        userSettings.useRemote = false
        userSettings.remoteConfigId = null
    } else if (type === 'remote') {
        userSettings.localModel = ''
        userSettings.useRemote = true
    }
}

function getModelPayload() {
    const val = selectedModel.value
    if (!val) return { model: userSettings.localModel, useRemote: userSettings.useRemote }
    const colonIdx = val.indexOf(':')
    const type = val.slice(0, colonIdx)
    const modelName = val.slice(colonIdx + 1)
    if (type === 'local') return { model: modelName, useRemote: false }
    return { model: modelName, useRemote: true }
}

// 暴露刷新方法，供父组件调用（如设置页修改配置后）
function refresh() {
    loadModels()
}

defineExpose({ refresh, getModelPayload })
</script>