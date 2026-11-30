<template>
    <div class="pipeline-page">
        <NovelNav :novel-id="novelId" active="pipeline" />
        <div class="page-header">
            <el-button :icon="ArrowLeft" @click="goBack">返回小说</el-button>
            <h1>整卷生成流水线</h1>
        </div>

        <el-card shadow="never" class="box-card">
            <template #header><span>启动任务</span></template>
            <el-form label-width="120px" class="start-form">
                <el-form-item label="卷号">
                    <el-input-number v-model="volumeNumber" :min="1" :max="999" :controls="false" />
                    <span class="hint">建议填下一个空卷号（当前最大卷号 {{ maxVolumeNumber }}）</span>
                </el-form-item>
                <el-form-item label="生成模型">
                    <ModelSelector ref="modelSelectorRef" />
                </el-form-item>
                <el-form-item label="自动连续生成">
                    <el-switch v-model="autoContinue" />
                    <span class="hint">
                        关闭时先生成卷大纲后暂停，确认无误再点「继续」
                    </span>
                </el-form-item>
                <el-form-item>
                    <el-button type="primary" :loading="starting" :disabled="polling" @click="handleStart">
                        启动流水线
                    </el-button>
                </el-form-item>
            </el-form>
            <el-alert type="info" :closable="false" show-icon
                title="流水线在后台线程执行：卷大纲 → 全部章节大纲 → 逐章正文 → 卷摘要。耗时较长，可离开本页，回来时用任务 ID 查询进度。" />
        </el-card>

        <el-card v-if="task" shadow="never" class="box-card">
            <template #header>
                <div class="card-header">
                    <span>任务 #{{ task.id }}</span>
                    <el-tag :type="statusType(task.status)">{{ statusText(task.status) }}</el-tag>
                </div>
            </template>
            <div class="task-body">
                <el-progress :percentage="progressPercent" :status="progressStatus" :stroke-width="14" />
                <div class="task-meta">
                    <span>当前阶段：{{ stepText(task.current_step) }}</span>
                    <span>模型：{{ task.model }}</span>
                    <span>更新时间：{{ task.updated_at }}</span>
                </div>
                <div class="task-actions">
                    <el-button v-if="task.status === 'running'" type="warning" plain @click="handlePause">
                        暂停
                    </el-button>
                    <el-button v-if="task.status === 'paused'" type="primary" @click="handleResume">
                        继续
                    </el-button>
                    <el-button v-if="finished" @click="resetTask">清除任务</el-button>
                </div>
                <el-alert v-if="task.status === 'failed'" type="error" :closable="false" show-icon
                    title="任务失败，请检查后端日志与模型可用性" />
            </div>
        </el-card>
    </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft } from '@element-plus/icons-vue'
import { pipelineApi } from '@/api/pipeline'
import { volumeApi } from '@/api/volume'
import { useUserSettings } from '@/stores/userSettings'
import ModelSelector from '@/components/ModelSelector.vue'
import NovelNav from '@/components/NovelNav.vue'

const route = useRoute()
const router = useRouter()
const novelId = route.params.novelId
const userSettings = useUserSettings()
const modelSelectorRef = ref(null)

const volumeNumber = ref(1)
const maxVolumeNumber = ref(0)
const autoContinue = ref(true)
const starting = ref(false)
const task = ref(null)
const polling = ref(false)
let timer = null

const STORAGE_KEY = `novel_pipeline_task_${novelId}`

const STEP_TEXT = {
    outline: '生成卷大纲',
    chapter_outlines: '生成章节大纲',
    content: '生成正文',
    summary: '生成卷摘要'
}
const STATUS_TEXT = {
    pending: '等待中',
    running: '运行中',
    paused: '已暂停',
    completed: '已完成',
    failed: '失败'
}

const stepText = (s) => STEP_TEXT[s] || s || '-'
const statusText = (s) => STATUS_TEXT[s] || s || '-'
const statusType = (s) => {
    if (s === 'completed') return 'success'
    if (s === 'failed') return 'danger'
    if (s === 'paused') return 'warning'
    if (s === 'running') return 'primary'
    return 'info'
}

const progressPercent = computed(() => {
    const p = task.value?.progress ?? 0
    return Math.max(0, Math.min(100, p))
})

const progressStatus = computed(() => {
    if (task.value?.status === 'failed') return 'exception'
    if (task.value?.status === 'completed') return 'success'
    return ''
})

const finished = computed(() => ['completed', 'failed'].includes(task.value?.status))

function getSelectedModel() {
    const payload = modelSelectorRef.value?.getModelPayload?.() || {}
    return {
        model: payload.model || userSettings.localModel,
        useRemote: payload.useRemote ?? userSettings.useRemote
    }
}

async function loadVolumes() {
    try {
        const volumes = await volumeApi.list(novelId)
        maxVolumeNumber.value = volumes.reduce((max, v) => Math.max(max, v.volume_number), 0)
        volumeNumber.value = maxVolumeNumber.value + 1
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleStart() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    if (useRemote) {
        ElMessage.warning('流水线仅支持本地模型')
        return
    }
    starting.value = true
    try {
        const result = await pipelineApi.startVolume({
            novel_id: Number(novelId),
            volume_number: volumeNumber.value,
            model,
            auto_continue: autoContinue.value
        })
        ElMessage.success('流水线已启动')
        localStorage.setItem(STORAGE_KEY, String(result.task_id))
        await fetchTask(result.task_id)
        startPolling()
    } catch (e) {
        // 拦截器已提示
    } finally {
        starting.value = false
    }
}

async function fetchTask(taskId) {
    try {
        task.value = await pipelineApi.getTask(taskId)
    } catch (e) {
        stopPolling()
        localStorage.removeItem(STORAGE_KEY)
    }
}

function startPolling() {
    if (timer) return
    polling.value = true
    timer = setInterval(async () => {
        if (!task.value) return
        await fetchTask(task.value.id)
        if (finished.value || !task.value) stopPolling()
    }, 2000)
}

function stopPolling() {
    if (timer) clearInterval(timer)
    timer = null
    polling.value = false
}

async function handlePause() {
    try {
        await pipelineApi.pause(task.value.id)
        ElMessage.success('已暂停')
        await fetchTask(task.value.id)
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleResume() {
    try {
        await pipelineApi.resume(task.value.id)
        ElMessage.success('已继续')
        await fetchTask(task.value.id)
        startPolling()
    } catch (e) {
        // 拦截器已提示
    }
}

function resetTask() {
    stopPolling()
    task.value = null
    localStorage.removeItem(STORAGE_KEY)
    loadVolumes()
}

function goBack() {
    router.push({
        path: `/novels/${novelId}/volumes`,
        query: task.value?.volume_id ? { volumeId: task.value.volume_id } : {}
    })
}

onMounted(async () => {
    await loadVolumes()
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved) {
        await fetchTask(Number(saved))
        if (task.value && !finished.value) startPolling()
    }
})

onBeforeUnmount(stopPolling)
</script>

<style scoped>
.pipeline-page {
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
}

.start-form {
    max-width: 640px;
}

.hint {
    margin-left: 10px;
    font-size: 12px;
    color: #909399;
}

.task-body {
    display: flex;
    flex-direction: column;
    gap: 14px;
}

.task-meta {
    display: flex;
    gap: 24px;
    font-size: 13px;
    color: #606266;
    flex-wrap: wrap;
}

.task-actions {
    display: flex;
    gap: 10px;
}
</style>
