<template>
    <el-card shadow="never" class="skill-card">
        <template #header>
            <div class="card-header">
                <span>Skill 管理与反馈</span>
                <el-button size="small" :icon="Refresh" :loading="loading" @click="reloadAll">刷新</el-button>
            </div>
        </template>

        <el-tabs v-model="tab">
            <!-- 版本管理 -->
            <el-tab-pane label="版本管理" name="versions">
                <div class="toolbar">
                    <el-button type="primary" size="small" @click="openCreate">新建版本</el-button>
                    <el-button size="small" @click="openImport">导入 Markdown</el-button>
                    <span class="hint">当前激活版本：{{ activeName || '无' }}</span>
                </div>

                <el-table :data="versions" size="small" v-loading="loading">
                    <el-table-column prop="id" label="ID" width="60" />
                    <el-table-column prop="name" label="版本名称" min-width="180" show-overflow-tooltip />
                    <el-table-column label="状态" width="90" align="center">
                        <template #default="{ row }">
                            <el-tag size="small" :type="statusType(row.status)">
                                {{ statusText(row.status) }}
                            </el-tag>
                            <el-tag v-if="row.is_default" size="small" type="info" class="ml4">初始</el-tag>
                        </template>
                    </el-table-column>
                    <el-table-column prop="section_count" label="片段数" width="80" align="center" />
                    <el-table-column prop="activated_at" label="激活时间" width="160" />
                    <el-table-column label="操作" width="300" fixed="right">
                        <template #default="{ row }">
                            <el-button size="small" :disabled="row.status !== 'draft'" @click="openEdit(row)">
                                编辑
                            </el-button>
                            <el-button size="small" type="primary" plain :disabled="row.status === 'active'"
                                @click="handleActivate(row)">
                                {{ row.status === 'archived' ? '回滚到此版本' : '激活' }}
                            </el-button>
                            <el-button size="small" @click="openDiff(row)">对比</el-button>
                            <el-button size="small" @click="handleExport(row)">导出</el-button>
                            <el-button size="small" type="danger" plain :disabled="!canDelete(row)"
                                @click="handleDelete(row)">
                                删除
                            </el-button>
                        </template>
                    </el-table-column>
                    <template #empty>
                        <el-empty description="暂无 Skill 版本" :image-size="60" />
                    </template>
                </el-table>
            </el-tab-pane>

            <!-- 反馈数据 -->
            <el-tab-pane label="反馈数据" name="feedback">
                <div class="stat-row">
                    <div class="stat-box">
                        <div class="stat-value">{{ stats.total_logs || 0 }}</div>
                        <div class="stat-label">日志总数</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-value">{{ sumStat('generate') }}</div>
                        <div class="stat-label">生成次数</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-value">{{ sumStat('rewrite') }}</div>
                        <div class="stat-label">重写次数</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-value">{{ sumStat('warning_count') }}</div>
                        <div class="stat-label">自检告警</div>
                    </div>
                </div>

                <div class="toolbar">
                    <el-select v-model="filters.action" placeholder="全部动作" clearable size="small" style="width: 140px"
                        @change="loadFeedback(1)">
                        <el-option v-for="a in actions" :key="a.value" :label="a.label" :value="a.value" />
                    </el-select>
                    <el-select v-model="filters.section_key" placeholder="全部片段" clearable filterable size="small"
                        style="width: 220px" @change="loadFeedback(1)">
                        <el-option v-for="s in sections" :key="s.key" :label="s.label" :value="s.key" />
                    </el-select>
                    <el-select v-model="filters.skill_version_id" placeholder="全部版本" clearable size="small"
                        style="width: 180px" @change="loadFeedback(1)">
                        <el-option v-for="v in versions" :key="v.id" :label="v.name" :value="v.id" />
                    </el-select>
                    <el-button size="small" :icon="Refresh" @click="refreshFeedback">刷新</el-button>
                    <span class="hint">每 10 秒自动刷新</span>
                </div>

                <el-table :data="feedback.items" size="small" v-loading="feedbackLoading">
                    <el-table-column prop="created_at" label="时间" width="160" />
                    <el-table-column label="动作" width="90" align="center">
                        <template #default="{ row }">
                            <el-tag size="small" type="info">{{ actionText(row.action) }}</el-tag>
                        </template>
                    </el-table-column>
                    <el-table-column label="片段" width="160" show-overflow-tooltip>
                        <template #default="{ row }">{{ sectionLabel(row.section_key) }}</template>
                    </el-table-column>
                    <el-table-column prop="word_count" label="字数" width="80" align="center" />
                    <el-table-column prop="duration_ms" label="耗时(ms)" width="100" align="center" />
                    <el-table-column label="输出摘要" min-width="240" show-overflow-tooltip>
                        <template #default="{ row }">{{ row.output_excerpt }}</template>
                    </el-table-column>
                    <el-table-column label="标签" width="150">
                        <template #default="{ row }">
                            <el-select v-model="row.feedback_label" size="small" clearable placeholder="打标签"
                                @change="(val) => saveLabel(row, val)">
                                <el-option v-for="l in feedbackLabels" :key="l" :label="l" :value="l" />
                            </el-select>
                        </template>
                    </el-table-column>
                    <template #empty>
                        <el-empty description="暂无反馈日志，先生成一次正文试试" :image-size="60" />
                    </template>
                </el-table>

                <el-pagination class="pager" layout="total, prev, pager, next" :total="feedback.total"
                    :page-size="feedback.per_page" :current-page="feedback.page"
                    @current-change="loadFeedback" />
            </el-tab-pane>
        </el-tabs>

        <!-- 新建版本 -->
        <el-dialog v-model="createDialog" title="新建 Skill 版本" width="520px" :close-on-click-modal="false">
            <el-form :model="createForm" label-width="100px">
                <el-form-item label="版本名称" required>
                    <el-input v-model="createForm.name" placeholder="例如：恐怖氛围强化 v2" />
                </el-form-item>
                <el-form-item label="说明">
                    <el-input v-model="createForm.description" type="textarea" :rows="2" placeholder="本版本改了什么" />
                </el-form-item>
                <el-form-item label="基于版本">
                    <el-select v-model="createForm.base_version_id" clearable style="width: 100%"
                        placeholder="默认复制当前激活版本">
                        <el-option v-for="v in versions" :key="v.id" :label="`${v.name}（${statusText(v.status)}）`"
                            :value="v.id" />
                    </el-select>
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="createDialog = false">取消</el-button>
                <el-button type="primary" :loading="saving" @click="handleCreate">创建</el-button>
            </template>
        </el-dialog>

        <!-- 编辑 -->
        <el-dialog v-model="editDialog" title="编辑 Skill 版本（草稿）" width="860px" :close-on-click-modal="false">
            <el-form label-width="90px">
                <el-form-item label="版本名称" required>
                    <el-input v-model="editForm.name" />
                </el-form-item>
                <el-form-item label="说明">
                    <el-input v-model="editForm.description" type="textarea" :rows="2" />
                </el-form-item>
            </el-form>
            <el-collapse v-model="expandedSections">
                <el-collapse-item v-for="sec in editSections" :key="sec.key" :name="sec.key">
                    <template #title>
                        <span class="sec-title">{{ sec.label }}</span>
                        <el-tag size="small" type="info" class="ml4">{{ sec.key }}</el-tag>
                    </template>
                    <el-input v-model="sec.content" type="textarea" :autosize="{ minRows: 6, maxRows: 18}" />
                </el-collapse-item>
            </el-collapse>
            <template #footer>
                <el-button @click="editDialog = false">取消</el-button>
                <el-button type="primary" :loading="saving" @click="handleSaveEdit">保存</el-button>
            </template>
        </el-dialog>

        <!-- 对比 -->
        <el-dialog v-model="diffDialog" title="版本对比" width="860px">
            <div class="toolbar">
                <span>基准版本：{{ diffBase?.name }}</span>
                <el-select v-model="diffTargetId" placeholder="选择对比版本" size="small" style="width: 240px"
                    @change="runDiff">
                    <el-option v-for="v in diffCandidates" :key="v.id" :label="v.name" :value="v.id" />
                </el-select>
            </div>
            <div v-if="diffLoading" class="hint">对比中…</div>
            <div v-else-if="!diffs.length" class="hint">两个版本内容一致</div>
            <div v-else class="diff-list">
                <div v-for="d in diffs" :key="d.key" class="diff-block">
                    <div class="diff-title">{{ d.label }}（{{ d.key }}）</div>
                    <pre class="diff-text">{{ d.diff }}</pre>
                </div>
            </div>
        </el-dialog>

        <!-- 导入 -->
        <el-dialog v-model="importDialog" title="导入 Skill Markdown" width="760px" :close-on-click-modal="false">
            <el-input v-model="importText" type="textarea" :autosize="{ minRows: 12, maxRows: 24}"
                placeholder="粘贴导出的 Skill markdown（含 skill-section-start/end 标记）" />
            <template #footer>
                <el-button @click="importDialog = false">取消</el-button>
                <el-button type="primary" :loading="saving" @click="handleImport">导入为新草稿</el-button>
            </template>
        </el-dialog>
    </el-card>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { skillApi } from '@/api/skill'

const ACTIONS = [
    { value: 'generate', label: '生成' },
    { value: 'rewrite', label: '重写' },
    { value: 'rollback', label: '回滚' },
    { value: 'adopt', label: '采纳' },
    { value: 'delete', label: '删除' },
    { value: 'manual_edit', label: '手动编辑' }
]
const actions = ACTIONS

const tab = ref('versions')
const loading = ref(false)
const saving = ref(false)
const versions = ref([])
const sections = ref([])
const feedbackLabels = ref([])

const activeName = computed(() => versions.value.find((v) => v.status === 'active')?.name || '')

// ---- 新建 ----
const createDialog = ref(false)
const createForm = reactive({ name: '', description: '', base_version_id: null })

// ---- 编辑 ----
const editDialog = ref(false)
const editForm = reactive({ id: null, name: '', description: '' })
const editSections = ref([])
const expandedSections = ref([])

// ---- 对比 ----
const diffDialog = ref(false)
const diffBase = ref(null)
const diffTargetId = ref(null)
const diffLoading = ref(false)
const diffs = ref([])

// ---- 导入 ----
const importDialog = ref(false)
const importText = ref('')

// ---- 反馈 ----
const feedback = reactive({ items: [], total: 0, page: 1, per_page: 20 })
const feedbackLoading = ref(false)
const stats = reactive({ total_logs: 0, items: [] })
const filters = reactive({ action: '', section_key: '', skill_version_id: null })

function statusText(s) {
    return { active: '激活中', draft: '草稿', archived: '已归档' }[s] || s
}
function statusType(s) {
    return { active: 'success', draft: 'warning', archived: 'info' }[s] || 'info'
}
function actionText(a) {
    return ACTIONS.find((x) => x.value === a)?.label || a
}
function sectionLabel(key) {
    if (!key) return '—'
    return sections.value.find((s) => s.key === key)?.label || key
}
function canDelete(row) {
    return row.status !== 'active' && !row.is_default
}
function sumStat(field) {
    return (stats.items || []).reduce((acc, item) => acc + (item[field] || 0), 0)
}

async function loadVersions() {
    loading.value = true
    try {
        versions.value = await skillApi.list()
    } catch (e) {
        // 拦截器已提示
    } finally {
        loading.value = false
    }
}

async function loadMeta() {
    try {
        const meta = await skillApi.meta()
        sections.value = meta.sections || []
        feedbackLabels.value = meta.feedback_labels || []
    } catch (e) {
        // 拦截器已提示
    }
}

async function loadFeedback(page = feedback.page) {
    feedbackLoading.value = true
    try {
        const params = { page, per_page: feedback.per_page }
        if (filters.action) params.action = filters.action
        if (filters.section_key) params.section_key = filters.section_key
        if (filters.skill_version_id) params.skill_version_id = filters.skill_version_id
        const data = await skillApi.feedback(params)
        feedback.items = data.items || []
        feedback.total = data.total || 0
        feedback.page = data.page || 1
        feedback.per_page = data.per_page || 20
    } catch (e) {
        // 拦截器已提示
    } finally {
        feedbackLoading.value = false
    }
}

async function loadStats() {
    try {
        const data = await skillApi.feedbackStats()
        stats.total_logs = data.total_logs || 0
        stats.items = data.items || []
    } catch (e) {
        // 拦截器已提示
    }
}

function reloadAll() {
    loadVersions()
    loadMeta()
    loadStats()
    loadFeedback(1)
}

function refreshFeedback() {
    loadFeedback(feedback.page)
    loadStats()
}

// 反馈数据实时刷新：仅在反馈 tab 可见时每 10 秒拉取一次
let pollTimer = 0

function startPolling() {
    stopPolling()
    pollTimer = window.setInterval(() => {
        if (document.visibilityState === 'visible') refreshFeedback()
    }, 10000)
}

function stopPolling() {
    if (pollTimer) {
        window.clearInterval(pollTimer)
        pollTimer = 0
    }
}

watch(tab, (value) => {
    if (value === 'feedback') {
        refreshFeedback()
        startPolling()
    } else {
        stopPolling()
    }
})

onBeforeUnmount(stopPolling)

function openCreate() {
    createForm.name = ''
    createForm.description = ''
    createForm.base_version_id = null
    createDialog.value = true
}

async function handleCreate() {
    if (!createForm.name.trim()) {
        ElMessage.warning('请填写版本名称')
        return
    }
    saving.value = true
    try {
        await skillApi.create({
            name: createForm.name.trim(),
            description: createForm.description,
            base_version_id: createForm.base_version_id || null
        })
        ElMessage.success('版本已创建（草稿）')
        createDialog.value = false
        await loadVersions()
    } catch (e) {
        // 拦截器已提示
    } finally {
        saving.value = false
    }
}

async function openEdit(row) {
    try {
        const detail = await skillApi.detail(row.id)
        editForm.id = detail.id
        editForm.name = detail.name
        editForm.description = detail.description
        const data = detail.sections || {}
        const known = sections.value.map((s) => s.key)
        const rows = sections.value.map((s) => ({
            key: s.key,
            label: s.label,
            content: data[s.key] || ''
        }))
        Object.keys(data).filter((k) => !known.includes(k)).forEach((k) => {
            rows.push({ key: k, label: k, content: data[k] || '' })
        })
        editSections.value = rows
        expandedSections.value = rows.length ? [rows[0].key] : []
        editDialog.value = true
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleSaveEdit() {
    if (!editForm.name.trim()) {
        ElMessage.warning('版本名称不能为空')
        return
    }
    const payload = {}
    editSections.value.forEach((s) => {
        payload[s.key] = s.content
    })
    saving.value = true
    try {
        await skillApi.update(editForm.id, {
            name: editForm.name.trim(),
            description: editForm.description,
            sections: payload
        })
        ElMessage.success('已保存')
        editDialog.value = false
        await loadVersions()
    } catch (e) {
        // 拦截器已提示
    } finally {
        saving.value = false
    }
}

async function handleActivate(row) {
    const verb = row.status === 'archived' ? '回滚到' : '激活'
    try {
        await ElMessageBox.confirm(`确定${verb}版本「${row.name}」？`, '切换 Skill 版本', {
            type: 'warning',
            confirmButtonText: '确定',
            cancelButtonText: '取消'
        })
    } catch {
        return
    }
    try {
        await skillApi.activate(row.id)
        ElMessage.success('已切换，后续生成将使用该版本')
        await loadVersions()
        await loadFeedback(1)
        await loadStats()
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleDelete(row) {
    try {
        await ElMessageBox.confirm(`确定删除版本「${row.name}」？`, '删除版本', {
            type: 'warning',
            confirmButtonText: '删除',
            cancelButtonText: '取消'
        })
    } catch {
        return
    }
    try {
        await skillApi.remove(row.id)
        ElMessage.success('已删除')
        await loadVersions()
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleExport(row) {
    try {
        const data = await skillApi.exportMarkdown(row.id)
        const blob = new Blob([data.markdown || ''], { type: 'text/markdown;charset=utf-8' })
        const url = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        a.download = data.filename || `skill-${row.id}.md`
        document.body.appendChild(a)
        a.click()
        document.body.removeChild(a)
        URL.revokeObjectURL(url)
    } catch (e) {
        // 拦截器已提示
    }
}

const diffCandidates = computed(() => versions.value.filter((v) => v.id !== diffBase.value?.id))

function openDiff(row) {
    diffBase.value = row
    diffTargetId.value = null
    diffs.value = []
    diffDialog.value = true
}

async function runDiff() {
    if (!diffBase.value || !diffTargetId.value) return
    diffLoading.value = true
    try {
        const data = await skillApi.diff(diffBase.value.id, diffTargetId.value)
        diffs.value = data.diffs || []
    } catch (e) {
        // 拦截器已提示
    } finally {
        diffLoading.value = false
    }
}

function openImport() {
    importText.value = ''
    importDialog.value = true
}

async function handleImport() {
    if (!importText.value.trim()) {
        ElMessage.warning('请粘贴 markdown 内容')
        return
    }
    saving.value = true
    try {
        await skillApi.importMarkdown({ markdown: importText.value })
        ElMessage.success('已导入为新草稿版本')
        importDialog.value = false
        await loadVersions()
    } catch (e) {
        // 拦截器已提示
    } finally {
        saving.value = false
    }
}

async function saveLabel(row, val) {
    try {
        await skillApi.tagFeedback(row.id, val || null)
        ElMessage.success('标签已保存')
    } catch (e) {
        // 拦截器已提示
    }
}

onMounted(() => {
    reloadAll()
})
</script>

<style scoped>
.skill-card {
    margin-bottom: 16px;
    background: #fff;
}

.card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-weight: bold;
}

.toolbar {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 12px;
    flex-wrap: wrap;
}

.hint {
    color: #909399;
    font-size: 12px;
}

.ml4 {
    margin-left: 4px;
}

.stat-row {
    display: flex;
    gap: 12px;
    margin-bottom: 12px;
}

.stat-box {
    flex: 1;
    background: #f5f7fa;
    border-radius: 6px;
    padding: 12px;
    text-align: center;
}

.stat-value {
    font-size: 22px;
    font-weight: bold;
    color: #303133;
}

.stat-label {
    margin-top: 4px;
    font-size: 12px;
    color: #909399;
}

.sec-title {
    font-weight: 500;
    margin-right: 6px;
}

.diff-list {
    max-height: 60vh;
    overflow: auto;
}

.diff-block {
    margin-bottom: 12px;
}

.diff-title {
    font-size: 13px;
    font-weight: 600;
    margin-bottom: 4px;
}

.diff-text {
    background: #1e1e1e;
    color: #d4d4d4;
    padding: 10px;
    border-radius: 4px;
    font-size: 12px;
    white-space: pre-wrap;
    word-break: break-all;
    margin: 0;
}

.pager {
    margin-top: 12px;
    justify-content: flex-end;
}
</style>
