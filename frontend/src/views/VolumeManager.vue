<template>
    <div class="volume-page" v-loading="loading">
        <NovelNav :novel-id="novelId" active="volumes" />
        <div class="page-header">
            <el-button :icon="ArrowLeft" @click="goBack">返回小说</el-button>
            <h1>{{ novelTitle }}</h1>
            <div class="header-actions">
                <ModelSelector ref="modelSelectorRef" />
                <el-button :icon="User" @click="router.push(`/novels/${novelId}/characters`)">角色</el-button>
                <el-button :icon="Aim" @click="router.push(`/novels/${novelId}/foreshadows`)">伏笔</el-button>
                <el-button :icon="VideoPlay" @click="router.push(`/novels/${novelId}/pipeline`)">整卷生成</el-button>
            </div>
        </div>

        <div class="workflow-steps" aria-label="小说创作流程">
            <span>1. 总纲批量分卷草稿</span>
            <span class="step-separator">→</span>
            <span>2. 人工编辑并确认卷纲</span>
            <span class="step-separator">→</span>
            <span>3. 一次生成整卷章纲</span>
            <span class="step-separator">→</span>
            <span>4. 逐章写正文</span>
        </div>

        <div class="layout">
            <!-- 左侧：卷列表 -->
            <el-card class="side-card" shadow="never">
                <template #header>
                    <div class="card-header">
                        <span>卷列表</span>
                        <el-button size="small" @click="openCreateVolume">新增卷</el-button>
                    </div>
                </template>
                <div class="plan-panel">
                    <div class="plan-count">
                        <span>目标卷数</span>
                        <el-input-number v-model="planTargetCount" :min="1" :max="40" :step="1" step-strictly
                            controls-position="right" size="small" />
                    </div>
                    <el-button class="plan-button" type="primary" :loading="planningVolumes" @click="handlePlanVolumes">
                        按总纲批量分卷
                    </el-button>
                    <div class="plan-hint">根据主线总纲生成分卷草稿，已有卷不会被覆盖。</div>
                </div>
                <div v-if="!volumes.length" class="empty-tip">
                    <el-empty description="暂无卷，请先按总纲批量分卷" :image-size="60" />
                </div>
                <div v-else class="volume-list">
                    <div v-for="v in volumes" :key="v.id" class="volume-item"
                        :class="{ active: v.id === currentVolumeId }" @click="selectVolume(v)">
                        <div class="volume-item-main">
                            <div class="volume-item-title">第{{ v.volume_number }}卷 {{ v.title }}</div>
                            <div class="volume-item-meta">
                                <el-tag size="small" :type="volumeStatusType(v.status)">
                                    {{ volumeStatusText(v.status) }}
                                </el-tag>
                                <span>预计 {{ v.planned_chapters || 0 }} 章 · 已有 {{ v.chapter_count }} 章</span>
                            </div>
                        </div>
                        <el-button link type="danger" size="small" @click.stop="handleDeleteVolume(v)">删除</el-button>
                    </div>
                </div>
                <div class="side-footer">
                    <el-button size="small" type="primary" :loading="generatingVolume"
                        :disabled="!currentVolume" @click="handleRegenerateVolume">
                        AI 重写选中卷大纲
                    </el-button>
                    <el-button size="small" :loading="generatingVolume" @click="handleGenerateNextVolume">
                        新增下一卷
                    </el-button>
                </div>
            </el-card>

            <!-- 右侧：卷详情与章节 -->
            <div class="main-area">
                <el-card v-if="currentVolume" shadow="never" class="box-card">
                    <template #header>
                        <div class="card-header">
                            <div class="volume-heading">
                                <span>卷纲 · 第{{ currentVolume.volume_number }}卷 {{ currentVolume.title }}</span>
                                <el-tag size="small" :type="volumeStatusType(currentVolume.status)">
                                    {{ volumeStatusText(currentVolume.status) }}
                                </el-tag>
                            </div>
                            <div class="header-actions">
                                <el-button size="small" :loading="savingVolume" :disabled="confirmingVolume"
                                    @click="handleSaveOutline">保存卷纲</el-button>
                                <el-button type="primary" size="small" :loading="confirmingVolume"
                                    :disabled="savingVolume" @click="handleSaveAndConfirm">保存并确认卷纲</el-button>
                                <el-button size="small" :loading="compressing" @click="handleCompressSummary">
                                    生成卷摘要
                                </el-button>
                            </div>
                        </div>
                    </template>
                    <el-form label-width="90px" class="volume-edit-form">
                        <el-form-item label="卷标题" required>
                            <el-input v-model="volumeTitleDraft" placeholder="请输入卷标题" />
                        </el-form-item>
                        <el-form-item label="预计章数" required>
                            <el-input-number v-model="plannedChaptersDraft" :min="1" :max="100" :step="1"
                                step-strictly controls-position="right" />
                            <span class="form-hint inline-hint">用于生成本卷章纲时的默认总章数</span>
                        </el-form-item>
                        <el-form-item label="完整卷纲" required>
                            <el-input v-model="outlineDraft" type="textarea" :rows="12"
                                placeholder="本卷核心冲突、关键事件、角色变化、卷末高潮..." />
                            <div class="form-hint">保存对卷纲或预计章数的修改后，已确认卷会回到待确认状态。</div>
                        </el-form-item>
                    </el-form>
                </el-card>

                <el-card v-if="currentVolume && currentVolume.compressed_summary" shadow="never" class="box-card">
                    <template #header>
                        <div class="card-header">
                            <span>卷摘要（AI 压缩）</span>
                            <span v-if="currentVolume.summary_generated_at" class="sub-hint">
                                生成于 {{ currentVolume.summary_generated_at }}
                            </span>
                        </div>
                    </template>
                    <p class="compressed-text">{{ currentVolume.compressed_summary }}</p>
                    <div v-if="currentVolume.key_events && currentVolume.key_events.length" class="summary-block">
                        <div class="summary-label">关键事件</div>
                        <el-tag v-for="(ev, idx) in currentVolume.key_events" :key="idx" size="small" type="info"
                            class="event-tag">{{ ev }}</el-tag>
                    </div>
                    <div v-if="arcEntries.length" class="summary-block">
                        <div class="summary-label">角色成长</div>
                        <div v-for="[name, arc] in arcEntries" :key="name" class="arc-line">
                            <strong>{{ name }}：</strong>{{ arc }}
                        </div>
                    </div>
                </el-card>

                <el-card v-if="currentVolume" shadow="never" class="box-card">
                    <template #header>
                        <div class="card-header">
                            <span>章节列表</span>
                            <div class="header-actions chapter-header-actions">
                                <el-input v-model="chapterKeyword" placeholder="筛选章节" clearable size="small"
                                    style="width: 160px" />
                                <el-tooltip content="请先保存并确认卷纲" :disabled="canGenerateOutlines">
                                    <span>
                                        <el-button type="primary" size="small" :disabled="!canGenerateOutlines"
                                            @click="openGenerateOutlines">生成本卷章纲</el-button>
                                    </span>
                                </el-tooltip>
                                <el-button size="small" :loading="generatingChapter" @click="handleGenerateChapter">
                                    补下一章纲
                                </el-button>
                                <el-button size="small" @click="openCreateChapter">新增章节</el-button>
                            </div>
                        </div>
                    </template>
                    <el-table :data="chapters" v-loading="loadingChapters" style="width: 100%">
                        <el-table-column prop="chapter_number" label="章号" width="80" align="center" />
                        <el-table-column label="标题" min-width="220">
                            <template #default="{ row }">
                                <el-link type="primary" @click="goReader(row)">
                                    {{ row.title || `第${row.chapter_number}章` }}
                                </el-link>
                            </template>
                        </el-table-column>
                        <el-table-column label="状态" width="100">
                            <template #default="{ row }">
                                <el-tag size="small" :type="statusType(row.status)">{{ statusText(row.status) }}</el-tag>
                            </template>
                        </el-table-column>
                        <el-table-column prop="word_count" label="字数" width="100" align="right" />
                        <el-table-column label="操作" width="260" fixed="right">
                            <template #default="{ row }">
                                <el-button size="small" @click="goReader(row)">阅读</el-button>
                                <el-button size="small" type="primary" @click="goEditor(row)">编辑</el-button>
                                <el-button size="small" :disabled="row.chapter_number <= 1" @click="moveChapter(row, -1)">上移</el-button>
                                <el-button size="small" :disabled="row.chapter_number >= nextChapterNumber - 1"
                                    @click="moveChapter(row, 1)">下移</el-button>
                                <el-button size="small" type="danger" @click="handleDeleteChapter(row)">删除</el-button>
                            </template>
                        </el-table-column>
                        <template #empty>
                            <el-empty
                                :description="canGenerateOutlines ? '本卷还没有章节，可生成本卷章纲' : '请先保存并确认卷纲，再生成本卷章纲'"
                                :image-size="60" />
                        </template>
                    </el-table>
                    <div class="pager">
                        <el-pagination background layout="total, prev, pager, next, sizes" :total="chapterTotal"
                            :page-size="chapterPageSize" :current-page="chapterPage" :page-sizes="[10, 20, 50, 100]"
                            @current-change="handleChapterPageChange" @size-change="handleChapterSizeChange" />
                    </div>
                </el-card>

                <el-empty v-if="!currentVolume && !loading"
                    :description="volumes.length ? '请选择一个卷' : '请先使用左侧“按总纲批量分卷”创建草稿卷，再逐卷编辑并确认卷纲'" />
            </div>
        </div>

        <!-- 新增卷 -->
        <el-dialog v-model="createVolumeDialog" title="新增卷" width="480px" :close-on-click-modal="false">
            <el-form :model="volumeForm" label-width="80px">
                <el-form-item label="卷标题" required>
                    <el-input v-model="volumeForm.title" placeholder="例如：第一卷 风起云涌" />
                </el-form-item>
                <el-form-item label="卷简介">
                    <el-input v-model="volumeForm.summary" type="textarea" :rows="3" placeholder="可选" />
                </el-form-item>
                <el-form-item label="插入位置">
                    <el-select v-model="volumeForm.insert_at" placeholder="默认追加到末尾" clearable style="width: 100%">
                        <el-option :value="null" label="追加到末尾" />
                        <el-option v-for="vol in volumes" :key="vol.id"
                            :label="`插入到第 ${vol.volume_number} 卷之前`" :value="vol.volume_number" />
                    </el-select>
                    <div v-if="volumeForm.insert_at" class="insert-tip">
                        第 {{ volumeForm.insert_at }} 卷及之后的卷会自动后移一位，章节内容不受影响。
                    </div>
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="createVolumeDialog = false">取消</el-button>
                <el-button type="primary" :loading="creatingVolume" @click="handleCreateVolume">创建</el-button>
            </template>
        </el-dialog>

        <!-- 新增章节 -->
        <el-dialog v-model="createChapterDialog" title="新增章节" width="480px" :close-on-click-modal="false">
            <el-form :model="chapterForm" label-width="80px">
                <el-form-item label="章节标题">
                    <el-input v-model="chapterForm.title" placeholder="留空则自动命名为第 N 章" />
                </el-form-item>
                <el-form-item label="章纲">
                    <el-input v-model="chapterForm.outline" type="textarea" :rows="4" placeholder="可选：本章要发生的核心事件" />
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="createChapterDialog = false">取消</el-button>
                <el-button type="primary" :loading="creatingChapter" @click="handleCreateChapter">创建</el-button>
            </template>
        </el-dialog>

        <!-- 生成本卷章纲 -->
        <el-dialog v-model="generateOutlinesDialog" title="生成本卷章纲" width="480px" :close-on-click-modal="false">
            <el-form label-width="90px">
                <el-form-item label="总章数" required>
                    <el-input-number v-model="outlinesChapterCount" :min="1" :max="100" :step="1" step-strictly
                        controls-position="right" />
                    <div class="form-hint">默认使用本卷预计章数，可设置为 1-100 章。</div>
                </el-form-item>
                <el-form-item label="已有章纲">
                    <el-checkbox v-model="overwriteOutlines">覆盖无正文的已有章纲</el-checkbox>
                    <div class="form-hint">默认保留已有章纲；无论是否覆盖，已有正文的章节都会跳过。</div>
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="generateOutlinesDialog = false">取消</el-button>
                <el-button type="primary" :loading="generatingOutlines" @click="handleGenerateOutlines">
                    开始生成
                </el-button>
            </template>
        </el-dialog>
    </div>
</template>

<script setup>
import { ref, computed, onMounted, watch, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, Aim, User, VideoPlay } from '@element-plus/icons-vue'
import { novelApi } from '@/api/novel'
import { volumeApi } from '@/api/volume'
import { chapterApi } from '@/api/chapter'
import { BusinessError } from '@/api/request'
import { useUserSettings } from '@/stores/userSettings'
import ModelSelector from '@/components/ModelSelector.vue'
import NovelNav from '@/components/NovelNav.vue'

const route = useRoute()
const router = useRouter()
const novelId = route.params.novelId
const userSettings = useUserSettings()
const modelSelectorRef = ref(null)

const loading = ref(false)
const novelTitle = ref('')
const volumes = ref([])
const currentVolumeId = ref(null)
const chapters = ref([])
const chapterKeyword = ref('')
const chapterPage = ref(1)
const chapterPageSize = ref(10)
const chapterTotal = ref(0)
const nextChapterNumber = ref(1)
const loadingChapters = ref(false)
const volumeTitleDraft = ref('')
const plannedChaptersDraft = ref(12)
const outlineDraft = ref('')
let chapterSearchTimer = 0

const createVolumeDialog = ref(false)
const creatingVolume = ref(false)
const volumeForm = ref({ title: '', summary: '', insert_at: null })

const createChapterDialog = ref(false)
const creatingChapter = ref(false)
const chapterForm = ref({ title: '', outline: '' })

const planTargetCount = ref(12)
const planningVolumes = ref(false)
const generatingVolume = ref(false)
const savingVolume = ref(false)
const confirmingVolume = ref(false)
const compressing = ref(false)

const generateOutlinesDialog = ref(false)
const outlinesChapterCount = ref(12)
const overwriteOutlines = ref(false)
const generatingOutlines = ref(false)
const generatingChapter = ref(false)

const currentVolume = computed(() => volumes.value.find((v) => v.id === currentVolumeId.value) || null)
const arcEntries = computed(() => Object.entries(currentVolume.value?.character_arcs || {}))
const canGenerateOutlines = computed(() => ['confirmed', 'chapters_ready'].includes(currentVolume.value?.status))

const STATUS_TEXT = { draft: '草稿', outline: '章纲', completed: '已完成', generating: '生成中' }
const STATUS_TYPE = { draft: 'info', outline: 'warning', completed: 'success', generating: 'primary' }
const statusText = (s) => STATUS_TEXT[s] || s || '草稿'
const statusType = (s) => STATUS_TYPE[s] || 'info'
const VOLUME_STATUS_TEXT = { draft: '待确认', confirmed: '卷纲已确认', chapters_ready: '章纲已生成' }
const VOLUME_STATUS_TYPE = { draft: 'warning', confirmed: 'success', chapters_ready: 'primary' }
const volumeStatusText = (s) => VOLUME_STATUS_TEXT[s] || s || '待确认'
const volumeStatusType = (s) => VOLUME_STATUS_TYPE[s] || 'info'

function getSelectedModel() {
    const payload = modelSelectorRef.value?.getModelPayload?.() || {}
    return {
        model: payload.model || userSettings.localModel,
        useRemote: payload.useRemote ?? userSettings.useRemote
    }
}

async function loadNovel() {
    try {
        const data = await novelApi.get(novelId)
        novelTitle.value = data.title || ''
        // 按全书目标字数推导建议卷数：单章约 2700 字、每卷约 16 章，与后端 scale_service 对齐
        if (data.target_words) {
            const derived = Math.round(Math.round(data.target_words / 2700) / 16)
            planTargetCount.value = Math.min(40, Math.max(3, derived))
        }
    } catch (e) {
        // 拦截器已提示
    }
}

async function loadVolumes() {
    loading.value = true
    try {
        volumes.value = await volumeApi.list(novelId)
        const queryId = Number(route.query.volumeId)
        if (queryId && volumes.value.some((v) => v.id === queryId)) {
            currentVolumeId.value = queryId
        } else if (!currentVolumeId.value && volumes.value.length) {
            currentVolumeId.value = volumes.value[0].id
        } else if (!volumes.value.some((v) => v.id === currentVolumeId.value)) {
            currentVolumeId.value = volumes.value[0]?.id || null
        }
        if (currentVolumeId.value) {
            selectVolume(currentVolume.value, false)
        } else {
            chapters.value = []
            volumeTitleDraft.value = ''
            plannedChaptersDraft.value = 12
            outlineDraft.value = ''
        }
    } catch (e) {
        // 拦截器已提示
    } finally {
        loading.value = false
    }
}

function selectVolume(volume, updateQuery = true) {
    if (!volume) return
    currentVolumeId.value = volume.id
    volumeTitleDraft.value = volume.title || ''
    plannedChaptersDraft.value = volume.planned_chapters || 12
    outlineDraft.value = volume.outline || volume.summary || ''
    chapterPage.value = 1
    if (updateQuery) {
        router.replace({ query: { ...route.query, volumeId: volume.id } })
    }
    loadChapters()
}

async function loadChapters() {
    if (!currentVolumeId.value) return
    loadingChapters.value = true
    try {
        const data = await chapterApi.listByVolume(currentVolumeId.value, {
            page: chapterPage.value,
            per_page: chapterPageSize.value,
            keyword: chapterKeyword.value.trim()
        })
        chapters.value = data.items || []
        chapterTotal.value = data.total || 0
        nextChapterNumber.value = data.next_chapter_number || (data.total || 0) + 1
        if (data.page && data.page !== chapterPage.value) chapterPage.value = data.page
    } catch (e) {
        // 拦截器已提示
    } finally {
        loadingChapters.value = false
    }
}

// 章节筛选走服务端，输入防抖
watch(chapterKeyword, () => {
    if (chapterSearchTimer) clearTimeout(chapterSearchTimer)
    chapterSearchTimer = setTimeout(() => {
        chapterSearchTimer = 0
        chapterPage.value = 1
        loadChapters()
    }, 350)
})

function handleChapterPageChange(page) {
    chapterPage.value = page
    loadChapters()
}

function handleChapterSizeChange(size) {
    chapterPageSize.value = size
    chapterPage.value = 1
    loadChapters()
}

onBeforeUnmount(() => {
    if (chapterSearchTimer) clearTimeout(chapterSearchTimer)
})

function openCreateVolume() {
    volumeForm.value = { title: '', summary: '', insert_at: null }
    createVolumeDialog.value = true
}

async function handleCreateVolume() {
    if (!volumeForm.value.title.trim()) {
        ElMessage.warning('卷标题不能为空')
        return
    }
    creatingVolume.value = true
    try {
        const result = await volumeApi.create(novelId, {
            title: volumeForm.value.title.trim(),
            summary: volumeForm.value.summary.trim(),
            insert_at: volumeForm.value.insert_at || null
        })
        if (result?.shifted) {
            ElMessage.warning(`新增卷成功，后续 ${result.shifted} 卷已自动后移`)
        } else {
            ElMessage.success('新增卷成功')
        }
        createVolumeDialog.value = false
        await loadVolumes()
    } catch (e) {
        // 拦截器已提示
    } finally {
        creatingVolume.value = false
    }
}

async function handleDeleteVolume(volume) {
    try {
        await ElMessageBox.confirm(
            `删除「第${volume.volume_number}卷 ${volume.title}」会连同其下 ${volume.chapter_count} 个章节一起删除，且不可恢复。确定继续？`,
            '删除卷',
            { type: 'warning', confirmButtonText: '确定删除', cancelButtonText: '取消' }
        )
    } catch {
        return
    }
    try {
        await volumeApi.remove(volume.id)
        ElMessage.success('删除成功')
        if (currentVolumeId.value === volume.id) currentVolumeId.value = null
        await loadVolumes()
    } catch (e) {
        // 拦截器已提示
    }
}

async function handlePlanVolumes() {
    const targetCount = Number(planTargetCount.value)
    if (!Number.isInteger(targetCount) || targetCount < 1 || targetCount > 40) {
        ElMessage.warning('目标卷数必须为 1-40 的整数')
        return
    }
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    try {
        await ElMessageBox.confirm(
            `将根据主线总纲规划至 ${targetCount} 卷，已存在的卷不会被覆盖。确定开始？`,
            '按总纲批量分卷',
            { type: 'info', confirmButtonText: '开始分卷', cancelButtonText: '取消' }
        )
    } catch {
        return
    }
    planningVolumes.value = true
    try {
        const result = await volumeApi.plan(novelId, targetCount, model, useRemote)
        ElMessage({
            type: result.created_count > 0 ? 'success' : 'warning',
            message: `分卷规划完成：新建 ${result.created_count || 0} 卷，跳过 ${result.skipped_count || 0} 卷。请逐卷检查并确认卷纲。`,
            duration: 6000
        })
        await loadVolumes()
    } catch (e) {
        // 拦截器已提示
    } finally {
        planningVolumes.value = false
    }
}

async function saveVolume(showSuccess = true) {
    const volume = currentVolume.value
    if (!volume) return false
    const title = volumeTitleDraft.value.trim()
    const plannedChapters = Number(plannedChaptersDraft.value)
    if (!title) {
        ElMessage.warning('卷标题不能为空')
        return false
    }
    if (!Number.isInteger(plannedChapters) || plannedChapters < 1 || plannedChapters > 100) {
        ElMessage.warning('预计章数必须为 1-100 的整数')
        return false
    }
    const previousStatus = volume.status
    savingVolume.value = true
    try {
        const result = await volumeApi.update(volume.id, {
            title,
            summary: outlineDraft.value,
            planned_chapters: plannedChapters
        })
        volume.title = title
        volume.summary = outlineDraft.value
        volume.outline = outlineDraft.value
        volume.planned_chapters = plannedChapters
        volume.status = result?.status || volume.status
        const statusReset = ['confirmed', 'chapters_ready'].includes(previousStatus) && volume.status === 'draft'
        if (showSuccess) {
            ElMessage.success(statusReset ? '卷纲已保存，状态已回到待确认' : '卷纲已保存')
        }
        return true
    } catch (e) {
        // 拦截器已提示
        return false
    } finally {
        savingVolume.value = false
    }
}

async function handleSaveOutline() {
    await saveVolume()
}

async function handleSaveAndConfirm() {
    if (!currentVolume.value) return
    if (!outlineDraft.value.trim()) {
        ElMessage.warning('请先填写完整卷纲')
        return
    }
    const volumeId = currentVolume.value.id
    confirmingVolume.value = true
    try {
        const saved = await saveVolume(false)
        if (!saved) return
        await volumeApi.confirm(volumeId)
        const volume = volumes.value.find((v) => v.id === volumeId)
        if (volume) volume.status = 'confirmed'
        ElMessage.success('卷纲已保存并确认，可以生成本卷章纲')
    } catch (e) {
        // 拦截器已提示
    } finally {
        confirmingVolume.value = false
    }
}

async function handleRegenerateVolume() {
    if (!currentVolume.value) {
        ElMessage.warning('请先在左侧选择一个卷')
        return
    }
    const volume = currentVolume.value
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    try {
        await ElMessageBox.confirm(
            `将调用 AI 重写「第${volume.volume_number}卷 ${volume.title}」的卷纲，当前卷纲会被覆盖（可先保存）。确定继续？`,
            'AI 重写卷纲',
            { type: 'warning', confirmButtonText: '开始重写', cancelButtonText: '取消' }
        )
    } catch {
        return
    }
    generatingVolume.value = true
    try {
        await volumeApi.generateOutline(novelId, volume.volume_number, model, useRemote)
        ElMessage.success('卷大纲已重写，请检查后重新确认')
        const keepId = volume.id
        await loadVolumes()
        currentVolumeId.value = keepId
    } catch (e) {
        // 拦截器已提示
    } finally {
        generatingVolume.value = false
    }
}

async function handleGenerateNextVolume() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    const nextNumber = volumes.value.reduce((max, v) => Math.max(max, v.volume_number), 0) + 1
    try {
        await ElMessageBox.confirm(
            `将在末尾新增第 ${nextNumber} 卷并调用 AI 生成卷纲。若故事已在本卷收尾，通常无需再加。确定继续？`,
            '新增下一卷',
            { type: 'info', confirmButtonText: '开始生成', cancelButtonText: '取消' }
        )
    } catch {
        return
    }
    generatingVolume.value = true
    try {
        await volumeApi.generateOutline(novelId, nextNumber, model, useRemote)
        ElMessage.success('卷大纲生成成功')
        await loadVolumes()
    } catch (e) {
        // 拦截器已提示
    } finally {
        generatingVolume.value = false
    }
}

async function handleCompressSummary() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    if (!currentVolume.value) return
    compressing.value = true
    try {
        await volumeApi.compressSummary(currentVolume.value.id, model, useRemote)
        ElMessage.success('卷摘要生成成功')
        await loadVolumes()
    } catch (e) {
        // 拦截器已提示
    } finally {
        compressing.value = false
    }
}

function openCreateChapter() {
    chapterForm.value = { title: '', outline: '' }
    createChapterDialog.value = true
}

async function handleCreateChapter() {
    if (!currentVolumeId.value) return
    creatingChapter.value = true
    try {
        const result = await chapterApi.create(currentVolumeId.value, {
            title: chapterForm.value.title.trim(),
            outline: chapterForm.value.outline.trim()
        })
        ElMessage.success(`第 ${result.chapter_number} 章已创建`)
        createChapterDialog.value = false
        await loadChapters()
        await loadVolumes()
    } catch (e) {
        // 拦截器已提示
    } finally {
        creatingChapter.value = false
    }
}

function openGenerateOutlines() {
    if (!canGenerateOutlines.value || !currentVolume.value) {
        ElMessage.warning('请先保存并确认卷纲')
        return
    }
    const planned = Number(currentVolume.value.planned_chapters) || 12
    outlinesChapterCount.value = Math.min(100, Math.max(1, planned))
    overwriteOutlines.value = false
    generateOutlinesDialog.value = true
}

async function handleGenerateOutlines() {
    if (!currentVolume.value || !canGenerateOutlines.value) return
    const chapterCount = Number(outlinesChapterCount.value)
    if (!Number.isInteger(chapterCount) || chapterCount < 1 || chapterCount > 100) {
        ElMessage.warning('总章数必须为 1-100 的整数')
        return
    }
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    generatingOutlines.value = true
    try {
        const result = await chapterApi.generateOutlines(
            currentVolume.value.id,
            chapterCount,
            model,
            useRemote,
            overwriteOutlines.value
        )
        ElMessage({
            type: result.is_complete_plan ? 'success' : 'warning',
            message: `整卷章纲生成完成：新建 ${result.created_count || 0} 章，更新 ${result.updated_count || 0} 章，跳过 ${result.skipped_count || 0} 章；${result.is_complete_plan ? '章节路线完整' : '章节路线不完整，请检查并补充'}。`,
            duration: 6000
        })
        generateOutlinesDialog.value = false
        await loadChapters()
        await loadVolumes()
    } catch (e) {
        // 拦截器已提示
    } finally {
        generatingOutlines.value = false
    }
}

async function handleGenerateChapter() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    if (!currentVolume.value) return
    const nextNumber = nextChapterNumber.value
    generatingChapter.value = true
    try {
        await chapterApi.generateOutline(currentVolume.value.id, nextNumber, model, useRemote)
        ElMessage.success(`第 ${nextNumber} 章大纲已生成`)
        await loadChapters()
        await loadVolumes()
    } catch (e) {
        // 拦截器已提示
    } finally {
        generatingChapter.value = false
    }
}

/** 拉取整卷章节（用于重排，需要完整顺序） */
async function fetchAllChapters(volumeId) {
    const perPage = 200
    const first = await chapterApi.listByVolume(volumeId, { page: 1, per_page: perPage })
    const all = [...(first.items || [])]
    for (let p = 2; p <= (first.total_pages || 1); p++) {
        const res = await chapterApi.listByVolume(volumeId, { page: p, per_page: perPage })
        all.push(...(res.items || []))
    }
    return all
}

async function moveChapter(row, delta) {
    try {
        const full = await fetchAllChapters(currentVolumeId.value)
        const index = full.findIndex((c) => c.id === row.id)
        const target = index + delta
        if (index < 0 || target < 0 || target >= full.length) return
        const order = full.map((c) => c.id)
        ;[order[index], order[target]] = [order[target], order[index]]
        await chapterApi.reorder(currentVolumeId.value, order)
        await loadChapters()
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleDeleteChapter(row) {
    const label = `第${row.chapter_number}章 ${row.title || ''}`.trim()
    try {
        await ElMessageBox.confirm(`确定删除「${label}」？`, '删除章节', {
            type: 'warning',
            confirmButtonText: '删除',
            cancelButtonText: '取消'
        })
    } catch {
        return
    }
    try {
        await chapterApi.remove(row.id)
        ElMessage.success('删除成功')
        await loadChapters()
        await loadVolumes()
    } catch (e) {
        if (e instanceof BusinessError && e.data) {
            const report = e.data
            const lines = (report.risks || []).map((r) => `· ${r.description || JSON.stringify(r)}`)
            try {
                await ElMessageBox.confirm(
                    `该章节存在高风险依赖：\n${lines.join('\n') || '（详见影响分析）'}\n\n仍要强制删除吗？`,
                    '删除风险提示',
                    { type: 'error', confirmButtonText: '强制删除', cancelButtonText: '取消' }
                )
            } catch {
                return
            }
            try {
                await chapterApi.remove(row.id, true)
                ElMessage.success('已强制删除')
                await loadChapters()
                await loadVolumes()
            } catch (err) {
                // 拦截器已提示
            }
        }
    }
}

function goBack() {
    router.push(`/novels/${novelId}`)
}

function goReader(row) {
    router.push(`/novels/${novelId}/chapters/${row.id}`)
}

function goEditor(row) {
    router.push(`/novels/${novelId}/chapters/${row.id}/edit`)
}

onMounted(async () => {
    await loadNovel()
    await loadVolumes()
})
</script>

<style scoped>
.volume-page {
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
    flex: 1;
}

.workflow-steps {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
    margin-bottom: 16px;
    padding: 12px 16px;
    border: 1px solid #d9ecff;
    border-radius: 6px;
    background: #ecf5ff;
    color: #606266;
    font-size: 13px;
}

.step-separator {
    color: #409eff;
}

.header-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
}

.layout {
    display: flex;
    gap: 16px;
    align-items: flex-start;
}

.side-card {
    width: 340px;
    flex-shrink: 0;
}

.plan-panel {
    margin-bottom: 14px;
    padding-bottom: 14px;
    border-bottom: 1px solid #ebeef5;
}

.plan-count {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 10px;
    color: #606266;
    font-size: 13px;
}

.plan-button {
    width: 100%;
}

.plan-hint {
    margin-top: 8px;
    color: #909399;
    font-size: 12px;
    line-height: 1.6;
}

.main-area {
    flex: 1;
    min-width: 0;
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

.volume-list {
    display: flex;
    flex-direction: column;
    gap: 6px;
}

.volume-item {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 10px 12px;
    border-radius: 6px;
    cursor: pointer;
    border: 1px solid transparent;
    transition: background-color 0.15s;
}

.volume-item:hover {
    background-color: #f5f7fa;
}

.volume-item.active {
    background-color: #ecf5ff;
    border-color: #b3d8ff;
}

.volume-item-main {
    flex: 1;
    min-width: 0;
}

.volume-item-title {
    font-size: 14px;
    color: #303133;
}

.volume-item-meta {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    font-size: 12px;
    color: #909399;
    margin-top: 5px;
}

.volume-heading {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
}

.volume-edit-form {
    max-width: 1000px;
}

.volume-edit-form :deep(.el-form-item) {
    margin-bottom: 16px;
}

.volume-edit-form :deep(.el-textarea) {
    width: 100%;
}

.form-hint {
    width: 100%;
    margin-top: 5px;
    color: #909399;
    font-size: 12px;
    line-height: 1.5;
}

.inline-hint {
    width: auto;
    margin: 0 0 0 12px;
}

.chapter-header-actions {
    justify-content: flex-end;
}

.side-footer {
    margin-top: 12px;
    padding-top: 12px;
    border-top: 1px solid #ebeef5;
    text-align: center;
}

.empty-tip {
    padding: 8px 0;
}

.pager {
    display: flex;
    justify-content: flex-end;
    margin-top: 14px;
}

.compressed-text {
    margin: 0 0 12px;
    line-height: 1.8;
    color: #606266;
    white-space: pre-wrap;
}

.insert-tip {
    margin-top: 6px;
    font-size: 12px;
    line-height: 1.6;
    color: #909399;
}

.summary-block {
    margin-top: 8px;
}

.summary-label {
    font-size: 12px;
    color: #909399;
    margin-bottom: 6px;
}

.event-tag {
    margin: 0 6px 6px 0;
}

.arc-line {
    font-size: 13px;
    line-height: 1.8;
    color: #606266;
}

.sub-hint {
    font-size: 12px;
    font-weight: normal;
    color: #909399;
}
</style>
