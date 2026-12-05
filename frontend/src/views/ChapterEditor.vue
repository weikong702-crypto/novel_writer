<template>
    <div class="editor-page" v-loading="loading">
        <div class="page-header">
            <el-button :icon="ArrowLeft" @click="backToVolume">{{ isShort ? '返回作品设置' : '返回章节列表' }}</el-button>
            <el-input v-model="chapter.title" class="title-input" :readonly="isShort"
                :placeholder="isShort ? '短篇标题' : '章节标题'" />
            <el-tag :type="statusType(displayStatus)">{{ statusText(displayStatus) }}</el-tag>
            <div class="header-actions">
                <el-button :icon="View" @click="goReader">阅读</el-button>
                <el-button type="primary" :disabled="streaming" @click="handleSave">保存</el-button>
                <el-button v-if="!isShort" type="danger" plain :disabled="streaming" @click="handleDelete">删除</el-button>
            </div>
        </div>

        <!-- 短篇流程提示 -->
        <div v-if="isShort" class="short-guide" :class="{ 'is-ready': outlineReady }">
            <div class="short-guide-text">
                <strong>短篇创作</strong>
                <span>目标 {{ chapter.target_words }} 字 · 当前 {{ contentLength }} 字 · {{ outlineReady ? '大纲已就绪' : '尚未设置大纲' }}</span>
            </div>
            <el-button size="small" :type="outlineReady ? 'default' : 'primary'" @click="goNovelSettings">
                {{ outlineReady ? '查看 / 修改大纲' : '先去完善大纲' }}
            </el-button>
        </div>

        <!-- 章纲 -->
        <el-card v-if="!isShort" shadow="never" class="box-card">
            <template #header>
                <div class="card-header">
                    <span>章纲</span>
                    <div class="card-actions">
                        <ModelSelector ref="modelSelectorRef" />
                        <el-button size="small" :loading="generatingOutline" :disabled="streaming"
                            @click="handleGenerateOutline">
                            AI 生成章纲
                        </el-button>
                        <el-button size="small" type="primary" plain :disabled="streaming" @click="handleSaveOutline">
                            保存章纲
                        </el-button>
                    </div>
                </div>
            </template>
            <el-input v-model="chapter.outline" type="textarea" :rows="4" :disabled="streaming"
                placeholder="本章核心事件、场景、冲突与收尾..." />
        </el-card>

        <!-- 正文 -->
        <el-card shadow="never" class="box-card">
            <template #header>
                <div class="card-header">
                    <span>{{ isShort ? '短篇正文' : '正文' }}
                        <span class="word-count">{{ contentLength }} 字<template v-if="isShort"> / 目标 {{ chapter.target_words }} 字</template></span>
                    </span>
                    <div class="card-actions">
                        <ModelSelector v-if="isShort" ref="modelSelectorRef" />
                        <span v-if="streaming" class="stream-hint">{{ streamPhase }}</span>
                        <el-button v-if="streaming" type="danger" plain size="small" @click="stopStream">
                            停止生成
                        </el-button>
                        <template v-else>
                            <el-button size="small" type="success" :loading="generatingContent"
                                :disabled="isShort && !outlineReady" @click="handleGenerateContent">
                                {{ isShort ? 'AI 生成全文' : 'AI 生成正文' }}
                            </el-button>
                            <el-button size="small" @click="openModifyDialog">{{ isShort ? 'AI 整篇润色' : 'AI 全文修改' }}</el-button>
                            <el-button v-if="!isShort" size="small" :loading="loadingSuggestions" @click="handleSuggestions">
                                修改建议
                            </el-button>
                            <el-button v-if="!isShort" size="small" :loading="checkingConsistency" @click="handleConsistency">
                                一致性检查
                            </el-button>
                            <el-button size="small" :loading="checkingAiFlavor" @click="handleAiFlavor">
                                AI味检测
                            </el-button>
                            <el-button v-if="!isShort" size="small" :loading="generatingSummary" @click="handleSummary">
                                生成摘要
                            </el-button>
                            <el-button size="small" :icon="Clock" @click="openVersions">版本历史</el-button>
                        </template>
                    </div>
                </div>
            </template>
            <el-input ref="contentInputRef" v-model="chapter.content" type="textarea" :rows="24"
                :readonly="streaming" resize="vertical" :placeholder="isShort ? '完整短篇正文；草稿可手动编辑，确认后保存。' : '正文内容...'" />
        </el-card>

        <!-- 本次生成后的上下文沉淀与续写入口 -->
        <el-card v-if="generationResult && isShort" shadow="never" class="box-card result-card">
            <div class="short-result">
                <strong>短篇已保存</strong>
                <span>共 {{ generationResult.word_count || contentLength }} 字，{{ generationResult.total_segments || generationResult.segments }} 段</span>
                <el-tag v-if="generationResult.style_rewrite_count" type="success" size="small">
                    已定点改写 {{ generationResult.style_rewrite_count }} 段
                </el-tag>
            </div>
        </el-card>

        <el-card v-if="generationResult && !isShort" shadow="never" class="box-card result-card">
            <template #header>
                <div class="card-header">
                    <span>本章已保存，续写上下文整理结果</span>
                    <el-tag v-if="generationResult.style_rewrite_count" type="success" size="small">
                        已定点改写 {{ generationResult.style_rewrite_count }} 段
                    </el-tag>
                </div>
            </template>
            <el-alert v-if="postprocessWarnings.length" type="warning" :closable="false" show-icon
                title="正文已保存，部分上下文需要稍后补充" :description="postprocessWarnings.join('；')" />
            <div class="postprocess-list">
                <div class="postprocess-item">
                    <span>章节摘要</span>
                    <el-tag size="small" :type="postprocessSummary.summary_saved ? 'success' : 'info'">
                        {{ postprocessSummary.summary_saved ? '已保存' : '未生成' }}
                    </el-tag>
                </div>
                <div class="postprocess-item"><span>角色状态</span><strong>{{ postprocessSummary.character_states || 0 }} 条</strong></div>
                <div class="postprocess-item"><span>道具</span><strong>{{ postprocessSummary.items || 0 }} 件</strong></div>
                <div class="postprocess-item"><span>重大事件</span><strong>{{ postprocessSummary.major_events || 0 }} 个</strong></div>
                <div class="postprocess-item"><span>待回收伏笔</span><strong>{{ postprocessSummary.foreshadows || 0 }} 条</strong></div>
            </div>
            <div class="next-chapter-panel">
                <div class="next-chapter-copy">
                    <strong>下一步</strong>
                    <p v-if="generationResult.next_chapter_id">
                        下一章已在整卷路线中：第 {{ generationResult.next_chapter_number }} 章
                        {{ generationResult.next_chapter_title || '' }}。请先检查章纲，再继续生成正文。
                    </p>
                    <p v-else>
                        还没有下一章记录。可以补建下一章并生成章纲，也可以返回卷管理检查整卷章节路线。
                    </p>
                </div>
                <div class="next-chapter-actions">
                    <el-button v-if="generationResult.next_chapter_id" type="primary" @click="goNextChapter">
                        检查下一章纲
                    </el-button>
                    <el-button v-else type="primary" :loading="generatingNextOutline" @click="handleGenerateNextOutline">
                        补建并生成下一章纲
                    </el-button>
                    <el-button @click="backToVolume">返回整卷规划</el-button>
                </div>
            </div>
        </el-card>

        <!-- 摘要信息 -->
        <el-card v-if="!isShort && (chapter.detailed_summary || chapter.medium_summary || chapter.condensed_summary)"
            shadow="never" class="box-card">
            <template #header><span>摘要</span></template>
            <el-descriptions :column="1" border>
                <el-descriptions-item label="详细摘要">{{ chapter.detailed_summary || '-' }}</el-descriptions-item>
                <el-descriptions-item label="中等摘要">{{ chapter.medium_summary || '-' }}</el-descriptions-item>
                <el-descriptions-item label="精简摘要">{{ chapter.condensed_summary || '-' }}</el-descriptions-item>
                <el-descriptions-item label="章末悬念">{{ chapter.cliffhanger || '-' }}</el-descriptions-item>
            </el-descriptions>
        </el-card>

        <!-- 全文修改 -->
        <el-dialog v-model="modifyDialog" :title="isShort ? 'AI 整篇润色' : 'AI 全文修改'" width="520px" :close-on-click-modal="false">
            <el-input v-model="modifyInstruction" type="textarea" :rows="4"
                :placeholder="isShort ? '可选：不填则默认减少重复表达、优化节奏与对话。也可以写“保留全部情节和结局，压缩环境描写”' : '例如：把节奏加快，删掉重复的心理描写，对话更口语化'" />
            <template #footer>
                <el-button @click="modifyDialog = false">取消</el-button>
                <el-button type="primary" :loading="modifying" @click="handleModify">{{ isShort ? '生成润色候选稿' : '开始修改' }}</el-button>
            </template>
        </el-dialog>

        <el-dialog v-model="polishPreviewDialog" title="确认短篇润色候选稿" width="760px"
            :close-on-click-modal="false">
            <el-alert type="info" :closable="false" show-icon
                title="候选稿尚未写入正文；取消不会产生任何修改，确认替换前会自动保存旧版本。" />
            <el-input v-model="polishCandidate" type="textarea" :rows="18" class="polish-preview" />
            <template #footer>
                <el-button @click="polishPreviewDialog = false">取消</el-button>
                <el-button type="primary" :loading="modifying" @click="confirmPolish">确认替换并保存</el-button>
            </template>
        </el-dialog>

        <!-- AI 建议 -->
        <el-dialog v-model="suggestionsDialog" title="修改建议" width="760px">
            <el-alert type="info" :closable="false" show-icon
                title="以下是 AI 给出的修改建议，可一键应用全部建议到正文中" />
            <el-table :data="suggestions" max-height="420" style="margin-top: 12px">
                <el-table-column prop="issue_type" label="类型" width="120" />
                <el-table-column prop="location" label="位置" width="180" />
                <el-table-column prop="suggestion" label="建议" min-width="360" show-overflow-tooltip />
                <template #empty><el-empty description="暂无建议" :image-size="60" /></template>
            </el-table>
            <template #footer>
                <el-button @click="suggestionsDialog = false">关闭</el-button>
                <el-button v-if="suggestions.length" type="primary"
                    :loading="applyingSuggestions" @click="handleApplySuggestions">
                    一键应用全部建议（{{ suggestions.length }}条）
                </el-button>
            </template>
        </el-dialog>

        <!-- 一致性检查 -->
        <el-dialog v-model="consistencyDialog" title="一致性检查结果" width="640px">
            <template v-if="consistencyError">
                <el-alert type="error" :closable="false" show-icon
                    :title="`检查失败：${consistencyError}`" />
            </template>
            <template v-else-if="consistencyIssues.length">
                <el-alert type="warning" :closable="false" show-icon
                    :title="`共发现 ${consistencyIssues.length} 个问题，可逐个或一键全部修复`" />
                <el-table :data="consistencyIssues" class="consistency-table" style="margin-top: 12px">
                    <el-table-column label="严重" width="70" align="center">
                        <template #default="{ row }">
                            <el-tag size="small" :type="severityTagType(row.severity)">
                                {{ severityLabel(row.severity) }}
                            </el-tag>
                        </template>
                    </el-table-column>
                    <el-table-column prop="description" label="问题描述" min-width="240" show-overflow-tooltip />
                    <el-table-column prop="suggested_fix" label="建议修复" min-width="200" show-overflow-tooltip />
                    <el-table-column label="操作" width="140" fixed="right">
                        <template #default="{ row }">
                            <el-button size="small" type="primary" plain :loading="fixingIndex === row._idx"
                                @click="handleFixConsistency(row, chapterId)">一键修复</el-button>
                        </template>
                    </el-table-column>
                </el-table>
            </template>
            <template v-else>
                <el-alert type="success" :closable="false" show-icon title="未发现明显问题" />
            </template>
            <template #footer>
                <el-button @click="consistencyDialog = false">关闭</el-button>
                <el-button v-if="consistencyIssues.length" type="primary"
                    :loading="fixingAll" @click="handleFixAll">一键修复全部（{{ consistencyIssues.length }}个问题）</el-button>
            </template>
        </el-dialog>

        <!-- AI 味检测 -->
        <el-dialog v-model="aiFlavorDialog" title="AI 味检测" width="680px">
            <div class="ai-flavor-summary">
                <el-progress type="dashboard" :percentage="aiFlavorResult.score" :width="110"
                    :color="aiFlavorColor" />
                <div class="ai-flavor-meta">
                    <div class="ai-flavor-grade">{{ aiFlavorResult.grade }}</div>
                    <div class="ai-flavor-sub">
                        全文 {{ aiFlavorResult.chars }} 字 · 命中 {{ aiFlavorResult.hit_total }} 处
                        <template v-if="aiFlavorResult.structural?.length">
                            · {{ aiFlavorResult.structural.length }} 个结构问题
                        </template>
                    </div>
                </div>
            </div>

            <template v-if="aiFlavorResult.issues?.length">
                <el-table :data="aiFlavorResult.issues" size="small" class="ai-flavor-table" max-height="240">
                    <el-table-column prop="label" label="命中项" width="150" show-overflow-tooltip />
                    <el-table-column prop="count" label="次数" width="60" align="center" />
                    <el-table-column prop="per_1000_chars" label="每千字" width="72" align="center" />
                    <el-table-column label="示例" min-width="180">
                        <template #default="{ row }">
                            <span class="ai-flavor-sample">{{ (row.samples || []).join(' ｜ ') }}</span>
                        </template>
                    </el-table-column>
                    <el-table-column prop="suggestion" label="改法" min-width="200" show-overflow-tooltip />
                </el-table>
            </template>

            <template v-if="aiFlavorResult.structural?.length">
                <el-divider content-position="left">结构问题</el-divider>
                <div v-for="(item, idx) in aiFlavorResult.structural" :key="idx" class="ai-flavor-structural">
                    <div class="structural-title">
                        <el-tag size="small" type="warning">{{ item.label }}</el-tag>
                        <span class="structural-detail">{{ item.detail }}</span>
                    </div>
                    <div class="structural-suggestion">{{ item.suggestion }}</div>
                </div>
            </template>

            <template v-if="aiFlavorResult.metrics?.length">
                <el-divider content-position="left">文本特征（统计指标）</el-divider>
                <div v-for="item in aiFlavorResult.metrics" :key="item.key" class="ai-flavor-structural">
                    <div class="structural-title">
                        <el-tag size="small" :type="item.penalty ? 'warning' : 'success'">{{ item.label }}</el-tag>
                        <span class="structural-detail">{{ item.value }} · {{ item.verdict }}</span>
                    </div>
                    <div class="structural-suggestion">{{ item.suggestion }}</div>
                </div>
            </template>

            <el-divider content-position="left">AI 深度分析</el-divider>
            <div v-if="aiAnalysisLoading" v-loading="true" class="ai-analysis-loading">
                正在让模型逐句诊断，请稍候…
            </div>
            <template v-else-if="aiAnalysis">
                <div class="ai-analysis-verdict">
                    <el-tag size="small" type="info">AI 相似度 {{ 100 - aiAnalysis.score }}</el-tag>
                    <span>{{ aiAnalysis.verdict || '模型未给出总体判断' }}</span>
                </div>
                <el-table v-if="aiAnalysis.samples?.length" :data="aiAnalysis.samples" size="small" max-height="240">
                    <el-table-column prop="quote" label="疑似 AI 句" min-width="200" show-overflow-tooltip />
                    <el-table-column prop="reason" label="原因" min-width="160" show-overflow-tooltip />
                    <el-table-column prop="rewrite" label="改写示范" min-width="200" show-overflow-tooltip />
                </el-table>
                <el-empty v-else description="模型没有指出明显 AI 句" :image-size="60" />
            </template>
            <el-alert v-else type="info" :closable="false" show-icon
                title="规则检测只能看词频和结构；点右下角「AI 深度分析」让模型逐句诊断，会给出具体句子和改写示范。" />

            <el-alert v-if="!aiFlavorResult.issues?.length && !aiFlavorResult.structural?.length"
                type="success" :closable="false" show-icon title="规则检测未发现明显 AI 味" />

            <template #footer>
                <el-button @click="aiFlavorDialog = false">关闭</el-button>
                <el-button :loading="aiAnalysisLoading" @click="handleAiAnalyze">AI 深度分析</el-button>
                <el-button type="primary" :loading="fixingAiFlavor"
                    :disabled="!aiFlavorResult.issues?.length && !aiFlavorResult.structural?.length"
                    @click="handleFixAiFlavor">
                    一键去 AI 味
                </el-button>
            </template>
        </el-dialog>

        <!-- 修复候选预览 -->
        <el-dialog v-model="fixPreviewDialog" title="AI 修复候选稿" width="640px">
            <el-alert type="info" :closable="false" show-icon
                title="以下是 AI 建议的修复后完整正文，请确认是否采纳" />
            <div class="fix-preview">{{ fixPreviewText }}</div>
            <template #footer>
                <el-button @click="fixPreviewDialog = false">取消</el-button>
                <el-button type="primary" :loading="fixing" @click="confirmFix">确认替换</el-button>
            </template>
        </el-dialog>

        <!-- AI 腔提示 -->
        <el-dialog v-model="warningsDialog" title="AI 腔检测" width="560px">
            <el-alert type="warning" :closable="false" show-icon
                title="检测到以下常见 AI 写作腔调，建议人工改写" />
            <el-table :data="styleWarnings" class="warning-table">
                <el-table-column prop="issue" label="问题" />
                <el-table-column prop="count" label="出现次数" width="100" align="center" />
                <el-table-column prop="per_1000_chars" label="每千字" width="100" align="center" />
            </el-table>
        </el-dialog>

        <!-- 版本历史 -->
        <el-drawer v-model="versionsDrawer" title="版本历史" size="560px">
            <el-table :data="versions" v-loading="loadingVersions">
                <el-table-column prop="version_number" label="版本" width="80" align="center" />
                <el-table-column prop="operation" label="操作" width="130" />
                <el-table-column prop="created_at" label="时间" width="170" />
                <el-table-column label="预览" min-width="200">
                    <template #default="{ row }">
                        <span class="preview-text">{{ row.preview }}</span>
                    </template>
                </el-table-column>
                <el-table-column label="操作" width="90">
                    <template #default="{ row }">
                        <el-button size="small" type="primary" plain @click="handleRestore(row)">回滚</el-button>
                    </template>
                </el-table-column>
                <template #empty><el-empty description="暂无版本记录" :image-size="60" /></template>
            </el-table>
        </el-drawer>
    </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, Clock, View } from '@element-plus/icons-vue'
import { chapterApi } from '@/api/chapter'
import { aiApi } from '@/api/ai'
import { BusinessError } from '@/api/request'
import { useUserSettings } from '@/stores/userSettings'
import ModelSelector from '@/components/ModelSelector.vue'

const route = useRoute()
const router = useRouter()
const novelId = route.params.novelId
const chapterId = route.params.chapterId
const userSettings = useUserSettings()
const modelSelectorRef = ref(null)
const contentInputRef = ref(null)

const loading = ref(false)
const chapter = ref({
    title: '', outline: '', content: '', status: 'draft',
    writing_mode: 'long', target_words: null
})

const generatingOutline = ref(false)
const generatingContent = ref(false)
const generatingNextOutline = ref(false)
const generatingSummary = ref(false)
const loadingSuggestions = ref(false)
const checkingConsistency = ref(false)
const modifying = ref(false)

const modifyDialog = ref(false)
const modifyInstruction = ref('')
const polishPreviewDialog = ref(false)
const polishCandidate = ref('')
const suggestionsDialog = ref(false)
const suggestions = ref([])
const consistencyDialog = ref(false)
const consistencyIssues = ref([])
const consistencyError = ref('')
const fixingIndex = ref(-1)
const fixingAll = ref(false)

const checkingAiFlavor = ref(false)
const fixingAiFlavor = ref(false)
const aiFlavorDialog = ref(false)
const aiFlavorResult = ref({ score: 0, grade: '', chars: 0, hit_total: 0, issues: [], structural: [], metrics: [] })
const aiAnalysis = ref(null)
const aiAnalysisLoading = ref(false)
const aiFlavorColor = computed(() => {
    const score = aiFlavorResult.value.score || 0
    if (score >= 85) return '#67c23a'
    if (score >= 70) return '#e6a23c'
    return '#f56c6c'
})
const applyingSuggestions = ref(false)
const fixPreviewDialog = ref(false)
const fixPreviewText = ref('')
const fixing = ref(false)
let fixPreviewPending = ''
const warningsDialog = ref(false)
const styleWarnings = ref([])
const generationResult = ref(null)

const versionsDrawer = ref(false)
const loadingVersions = ref(false)
const versions = ref([])

// 流式状态
const streaming = ref(false)
const streamPhase = ref('')
const displayStatus = ref('draft')
let streamAbort = null
let flushRaf = 0
let pendingText = ''

const isShort = computed(() => chapter.value.writing_mode === 'short')
const outlineReady = computed(() => !isShort.value || !!chapter.value.novel_outline_ready)
const contentLength = computed(() => (chapter.value.content || '').length)
const postprocessSummary = computed(() => generationResult.value?.postprocess_summary || {})
const postprocessWarnings = computed(() => generationResult.value?.postprocess_warnings || [])

const STATUS_TEXT = { draft: '草稿', outline: '章纲', completed: '已完成', generating: '生成中' }
const STATUS_TYPE = { draft: 'info', outline: 'warning', completed: 'success', generating: 'primary' }
const STREAM_PHASE_TEXT = {
    style_rewrite: '正在定点改写 AI 腔…',
    cliffhanger: '正在生成章末悬念…',
    saving: '正在保存正文…',
    memory: '正在整理摘要、角色、道具、事件与伏笔…'
}
const statusText = (s) => STATUS_TEXT[s] || s || '草稿'
const statusType = (s) => STATUS_TYPE[s] || 'info'

function getSelectedModel() {
    const payload = modelSelectorRef.value?.getModelPayload?.() || {}
    return {
        model: payload.model || userSettings.localModel,
        useRemote: payload.useRemote ?? userSettings.useRemote
    }
}

async function loadChapter() {
    loading.value = true
    try {
        const data = await chapterApi.get(chapterId)
        chapter.value = data
        displayStatus.value = data.status
    } catch (e) {
        // 拦截器已提示
    } finally {
        loading.value = false
    }
}

async function handleSave() {
    try {
        const payload = isShort.value
            ? { title: chapter.value.title, content: chapter.value.content }
            : {
                title: chapter.value.title,
                outline: chapter.value.outline,
                content: chapter.value.content
            }
        // 只有章纲状态的章节在写入正文后才升级为草稿
        if (displayStatus.value === 'outline' && (chapter.value.content || '').trim()) {
            payload.status = 'draft'
            displayStatus.value = 'draft'
        }
        await chapterApi.update(chapterId, payload)
        ElMessage.success('已保存')
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleSaveOutline() {
    try {
        await chapterApi.saveOutline(chapterId, chapter.value.outline)
        ElMessage.success('章纲已保存')
        if (displayStatus.value !== 'completed') {
            displayStatus.value = 'outline'
        }
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleGenerateOutline() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    generatingOutline.value = true
    try {
        await chapterApi.generateOutline(chapter.value.volume_id, chapter.value.chapter_number, model, useRemote)
        await loadChapter()
        ElMessage.success('章纲生成成功')
    } catch (e) {
        // 拦截器已提示
    } finally {
        generatingOutline.value = false
    }
}

function flushContent() {
    flushRaf = 0
    if (!pendingText) return
    chapter.value.content += pendingText
    pendingText = ''
    const textarea = contentInputRef.value?.textarea
    if (textarea) textarea.scrollTop = textarea.scrollHeight
}

function stopStream() {
    if (streamAbort) streamAbort.abort()
}

async function applyGenerationResult(result) {
    generationResult.value = result
    chapter.value.content = result.content || chapter.value.content
    chapter.value.cliffhanger = result.cliffhanger || ''
    chapter.value.title = result.title || chapter.value.title
    displayStatus.value = 'completed'
    styleWarnings.value = result.style_warnings || []
    await loadChapter()
    if (styleWarnings.value.length) warningsDialog.value = true
}

async function handleGenerateContent() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    if ((chapter.value.content || '').trim()) {
        try {
            await ElMessageBox.confirm(
                isShort.value
                    ? '重新生成会覆盖当前全文（旧内容会自动存为版本），继续？'
                    : 'AI 生成会覆盖当前正文（旧内容会自动存为版本），继续？',
                isShort.value ? '重新生成全文' : '生成正文', {
                    type: 'warning',
                    confirmButtonText: '开始生成',
                    cancelButtonText: '取消'
                })
        } catch {
            return
        }
    }

    generationResult.value = null

    // 远程 API 不支持流式，走普通生成
    if (useRemote) {
        generatingContent.value = true
        try {
            const result = await chapterApi.generateContent(chapterId, model, true)
            await applyGenerationResult(result)
            ElMessage.success(`生成完成，共 ${result.word_count || contentLength.value} 字`)
        } catch (e) {
            // 拦截器已提示
        } finally {
            generatingContent.value = false
        }
        return
    }

    const controller = new AbortController()
    streamAbort = controller
    streaming.value = true
    streamPhase.value = '正在连接模型…'
    chapter.value.content = ''
    pendingText = ''
    let finishedResult = null

    try {
        await chapterApi.streamGenerateContent(
            chapterId,
            model,
            (evt) => {
                if (evt.type === 'segment_start') {
                    streamPhase.value = `正在生成第 ${evt.index}${evt.total ? `/${evt.total}` : ''} 段…`
                } else if (evt.token) {
                    pendingText += evt.token
                    if (!flushRaf) flushRaf = requestAnimationFrame(flushContent)
                } else if (evt.type === 'segment_end') {
                    streamPhase.value = evt.discarded
                        ? `第 ${evt.index} 段内容过短，已丢弃并重试…`
                        : isShort.value
                            ? `第 ${evt.index}/${evt.total || '?'} 段完成（${evt.chars} 字）`
                            : `第 ${evt.index} 段完成（${evt.chars} 字），继续续写…`
                } else if (evt.type === 'phase') {
                    streamPhase.value = STREAM_PHASE_TEXT[evt.phase] || '正在处理…'
                } else if (evt.type === 'done') {
                    finishedResult = evt.result
                }
            },
            controller.signal
        )
        if (flushRaf) cancelAnimationFrame(flushRaf)
        flushContent()
        if (finishedResult) {
            await applyGenerationResult(finishedResult)
            ElMessage.success(isShort.value
                ? `短篇生成完成，共 ${finishedResult.word_count} 字`
                : `生成完成，共 ${finishedResult.word_count} 字，${finishedResult.segments} 段`)
        }
    } catch (e) {
        if (flushRaf) cancelAnimationFrame(flushRaf)
        flushRaf = 0
        pendingText = ''
        // 后端按段增量落库，中断后重新拉取，保留已生成内容
        await loadChapter()
        if (e.name === 'AbortError') {
            ElMessage.info('已停止生成，已生成内容已作为草稿保存')
        } else {
            ElMessage.error('生成未完成，已生成内容已保存为草稿；请检查模型服务后重试')
        }
    } finally {
        if (flushRaf) cancelAnimationFrame(flushRaf)
        flushRaf = 0
        streamAbort = null
        streaming.value = false
        streamPhase.value = ''
    }
}

function goNextChapter() {
    const nextId = generationResult.value?.next_chapter_id
    if (nextId) router.push(`/novels/${novelId}/chapters/${nextId}/edit`)
}

async function handleGenerateNextOutline() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    const nextNumber = generationResult.value?.next_chapter_number || chapter.value.chapter_number + 1
    generatingNextOutline.value = true
    try {
        await chapterApi.generateOutline(chapter.value.volume_id, nextNumber, model, useRemote)
        const nextChapter = await chapterApi.getByNumber(chapter.value.volume_id, nextNumber)
        ElMessage.success(`第 ${nextNumber} 章章纲已生成，请检查后写正文`)
        router.push(`/novels/${novelId}/chapters/${nextChapter.id}/edit`)
    } catch (e) {
        // 拦截器已提示
    } finally {
        generatingNextOutline.value = false
    }
}

function openModifyDialog() {
    if (!(chapter.value.content || '').trim()) {
        ElMessage.warning(isShort.value ? '正文为空，无法润色' : '正文为空，无法修改')
        return
    }
    modifyInstruction.value = ''
    modifyDialog.value = true
}

async function handleModify() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    if (!modifyInstruction.value.trim() && !isShort.value) {
        ElMessage.warning('请填写修改要求')
        return
    }
    modifying.value = true
    try {
        const result = await chapterApi.modify(chapterId, modifyInstruction.value.trim(), model, useRemote)
        modifyDialog.value = false
        if (result?.requires_confirmation) {
            polishCandidate.value = result.content || ''
            polishPreviewDialog.value = true
            ElMessage.success('润色候选稿已生成，原正文尚未修改')
        } else {
            await loadChapter()
            ElMessage.success('修改完成')
        }
    } catch (e) {
        const errMsg = e?.message || String(e)
        const isModelError = errMsg.includes('模型') || errMsg.includes('重试') || errMsg.includes('Connection') || errMsg.includes('refused')
        if (isModelError && !useRemote) {
            try {
                ElMessage.info('正在检测模型服务状态...')
                const ok = await aiApi.testModel(model)
                if (ok) {
                    ElMessage.error('模型可用但修改失败，请稍后重试或换一条修改要求')
                }
            } catch (_) {
                ElMessageBox.confirm(
                    'AI 模型服务不可用。请检查 Ollama 是否启动，或在设置中确认模型名称正确。',
                    '模型服务检测失败',
                    { confirmButtonText: '去设置', cancelButtonText: '取消', type: 'error' }
                ).then(() => router.push('/settings')).catch(() => {})
            }
        }
    } finally {
        modifying.value = false
    }
}

async function confirmPolish() {
    if (!polishCandidate.value.trim()) {
        ElMessage.warning('候选稿不能为空')
        return
    }
    modifying.value = true
    try {
        await chapterApi.update(chapterId, {
            title: chapter.value.title,
            content: polishCandidate.value
        })
        chapter.value.content = polishCandidate.value
        polishPreviewDialog.value = false
        ElMessage.success('润色稿已保存，旧正文已存入版本历史')
    } catch (e) {
        // 保存失败时保留候选稿，用户可重试
    } finally {
        modifying.value = false
    }
}

async function handleSuggestions() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    loadingSuggestions.value = true
    try {
        const result = await chapterApi.aiSuggestions(chapterId, model, useRemote)
        suggestions.value = Array.isArray(result) ? result : []
        suggestionsDialog.value = true
    } catch (e) {
        // 拦截器已提示
    } finally {
        loadingSuggestions.value = false
    }
}

async function handleConsistency() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    checkingConsistency.value = true
    consistencyError.value = ''
    consistencyIssues.value = []
    try {
        const result = await chapterApi.checkConsistency(chapterId, model, useRemote)
        const rawIssues = result?.issues
        const safeList = Array.isArray(rawIssues) ? rawIssues : []
        const issues = safeList.map((it, idx) => ({ ...it, _idx: idx }))
        consistencyIssues.value = issues
        consistencyDialog.value = true
    } catch (e) {
        consistencyError.value = e?.message || '未知错误'
        consistencyDialog.value = true
    } finally {
        checkingConsistency.value = false
    }
}

function severityTagType(severity) {
    if (severity === 'critical') return 'danger'
    if (severity === 'warning') return 'warning'
    return 'info'
}

function severityLabel(severity) {
    if (severity === 'critical') return '严重'
    if (severity === 'warning') return '警告'
    return '提示'
}

async function handleAiFlavor() {
    if (!(chapter.value.content || '').trim()) {
        ElMessage.warning('正文为空，无法检测 AI 味')
        return
    }
    checkingAiFlavor.value = true
    aiAnalysis.value = null
    try {
        const result = await chapterApi.checkAiFlavor(chapterId)
        aiFlavorResult.value = {
            score: result?.score ?? 0,
            grade: result?.grade || '',
            chars: result?.chars || 0,
            hit_total: result?.hit_total || 0,
            issues: Array.isArray(result?.issues) ? result.issues : [],
            structural: Array.isArray(result?.structural) ? result.structural : [],
            metrics: Array.isArray(result?.metrics) ? result.metrics : [],
        }
        aiFlavorDialog.value = true
    } catch (e) {
        // 拦截器已提示
    } finally {
        checkingAiFlavor.value = false
    }
}

async function handleAiAnalyze() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    aiAnalysisLoading.value = true
    try {
        aiAnalysis.value = await chapterApi.analyzeAiFlavor(chapterId, model, useRemote)
    } catch (e) {
        // 拦截器已提示
    } finally {
        aiAnalysisLoading.value = false
    }
}

async function handleFixAiFlavor() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    fixingAiFlavor.value = true
    try {
        const result = await chapterApi.fixAiFlavor(chapterId, model, useRemote)
        if (result?.content) chapter.value.content = result.content
        if (result?.after) aiFlavorResult.value = { ...aiFlavorResult.value, ...result.after }
        if (result?.changed) {
            ElMessage.success(`已改写 ${result.rewritten || 0} 段，AI 味评分 ${result.before?.score} → ${result.after?.score}`)
        } else {
            ElMessage.info('没有可自动改写的句子，正文保持不变')
        }
    } catch (e) {
        // 拦截器已提示
    } finally {
        fixingAiFlavor.value = false
    }
}

function fixPreviewTooShort(text) {
    const base = (chapter.value.content || '').length
    const minimum = Math.max(80, Math.floor(base * 0.5))
    return !text || text.length < minimum
}

async function handleFixConsistency(issue) {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    fixingIndex.value = issue._idx
    try {
        const result = await chapterApi.fixConsistency(
            chapterId, model,
            issue.description, issue.suggested_fix, issue.original_text || '', useRemote
        )
        fixPreviewPending = result?.new_content || ''
        if (fixPreviewTooShort(fixPreviewPending)) {
            ElMessage.error('AI 未返回有效修复内容')
            return
        }
        fixPreviewText.value = fixPreviewPending
        fixPreviewDialog.value = true
    } catch (e) {
        // 拦截器已提示
    } finally {
        fixingIndex.value = -1
    }
}

async function handleFixAll() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    if (!consistencyIssues.value.length) return
    fixingAll.value = true
    try {
        const issues = consistencyIssues.value.map(({ description, suggested_fix }) => ({ description, suggested_fix }))
        const result = await chapterApi.fixAllConsistency(chapterId, model, issues, useRemote)
        fixPreviewPending = result?.new_content || ''
        if (fixPreviewTooShort(fixPreviewPending)) {
            ElMessage.error('AI 未返回有效修复内容')
            return
        }
        fixPreviewText.value = fixPreviewPending
        fixPreviewDialog.value = true
    } catch (e) {
        // 拦截器已提示
    } finally {
        fixingAll.value = false
    }
}

async function handleApplySuggestions() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    if (!suggestions.value.length) return
    applyingSuggestions.value = true
    try {
        const result = await chapterApi.applySuggestions(
            chapterId, model,
            suggestions.value.map(({ issue_type, location, suggestion }) => ({ issue_type, location, suggestion })),
            useRemote
        )
        fixPreviewPending = result?.new_content || ''
        if (fixPreviewTooShort(fixPreviewPending)) {
            ElMessage.error('AI 未返回有效修改内容')
            return
        }
        fixPreviewText.value = fixPreviewPending
        suggestionsDialog.value = false
        fixPreviewDialog.value = true
    } catch (e) {
        // 拦截器已提示
    } finally {
        applyingSuggestions.value = false
    }
}

async function confirmFix() {
    if (!fixPreviewPending) return
    fixing.value = true
    try {
        await chapterApi.update(chapterId, {
            title: chapter.value.title,
            content: fixPreviewPending
        })
        chapter.value.content = fixPreviewPending
        fixPreviewDialog.value = false
        consistencyDialog.value = false
        ElMessage.success('修复已保存')
    } catch (e) {
        // 拦截器已提示
    } finally {
        fixing.value = false
    }
}

async function handleSummary() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    if (!(chapter.value.content || '').trim()) {
        ElMessage.warning('正文为空，无法生成摘要')
        return
    }
    generatingSummary.value = true
    try {
        await chapterApi.generateSummary(chapterId, model, useRemote)
        await loadChapter()
        ElMessage.success('摘要生成成功')
    } catch (e) {
        // 拦截器已提示
    } finally {
        generatingSummary.value = false
    }
}

async function openVersions() {
    versionsDrawer.value = true
    loadingVersions.value = true
    try {
        versions.value = await chapterApi.versions(chapterId)
    } catch (e) {
        // 拦截器已提示
    } finally {
        loadingVersions.value = false
    }
}

async function handleRestore(row) {
    try {
        await ElMessageBox.confirm(
            `回滚到版本 ${row.version_number}（${row.operation}）？当前内容会先保存为新版本。`,
            '回滚版本',
            { type: 'warning', confirmButtonText: '回滚', cancelButtonText: '取消' }
        )
    } catch {
        return
    }
    try {
        await chapterApi.restore(chapterId, row.id)
        ElMessage.success('回滚成功')
        versionsDrawer.value = false
        await loadChapter()
    } catch (e) {
        // 拦截器已提示
    }
}

async function handleDelete() {
    try {
        await ElMessageBox.confirm(`确定删除「第${chapter.value.chapter_number}章 ${chapter.value.title || ''}」？`, '删除章节', {
            type: 'warning',
            confirmButtonText: '删除',
            cancelButtonText: '取消'
        })
    } catch {
        return
    }
    try {
        await chapterApi.remove(chapterId)
        ElMessage.success('删除成功')
        backToVolume()
    } catch (e) {
        if (e instanceof BusinessError && e.data) {
            const lines = (e.data.risks || []).map((r) => `· ${r.description || JSON.stringify(r)}`)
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
                await chapterApi.remove(chapterId, true)
                ElMessage.success('已强制删除')
                backToVolume()
            } catch (err) {
                // 拦截器已提示
            }
        }
    }
}

function goReader() {
    router.push(`/novels/${novelId}/chapters/${chapterId}`)
}

function backToVolume() {
    if (isShort.value) {
        router.push(`/novels/${novelId}`)
        return
    }
    router.push({
        path: `/novels/${novelId}/volumes`,
        query: chapter.value.volume_id ? { volumeId: chapter.value.volume_id } : {}
    })
}

function goNovelSettings() {
    router.push(`/novels/${novelId}`)
}

onMounted(loadChapter)

onBeforeUnmount(() => {
    if (streamAbort) streamAbort.abort()
    if (flushRaf) cancelAnimationFrame(flushRaf)
    flushRaf = 0
})
</script>

<style scoped>
.editor-page {
    padding: 24px;
    background-color: #f0f2f5;
    min-height: calc(100vh - 56px);
}

.page-header {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 20px;
}

.title-input {
    width: 320px;
}

.header-actions {
    margin-left: auto;
    display: flex;
    gap: 10px;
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
    flex-wrap: wrap;
    gap: 8px;
}

.card-actions {
    display: flex;
    gap: 8px;
    align-items: center;
    flex-wrap: wrap;
    font-weight: normal;
}

.word-count {
    margin-left: 8px;
    font-size: 12px;
    font-weight: normal;
    color: #909399;
}

.stream-hint {
    font-size: 12px;
    color: #e6a23c;
}

.ai-flavor-summary {
    display: flex;
    align-items: center;
    gap: 20px;
    margin-bottom: 16px;
}

.ai-flavor-meta {
    display: flex;
    flex-direction: column;
    gap: 6px;
}

.ai-flavor-grade {
    font-size: 18px;
    font-weight: 600;
    color: #303133;
}

.ai-flavor-sub {
    font-size: 13px;
    color: #909399;
}

.ai-flavor-sample {
    font-size: 12px;
    color: #606266;
}

.ai-flavor-structural {
    margin-bottom: 12px;
    padding: 10px 12px;
    background: #fafafa;
    border-radius: 8px;
}

.structural-title {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 4px;
}

.structural-detail {
    font-size: 13px;
    color: #606266;
}

.ai-analysis-loading {
    height: 90px;
    display: flex;
    align-items: center;
    justify-content: center;
    color: #909399;
    font-size: 13px;
}

.ai-analysis-verdict {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 10px;
    font-size: 13px;
    color: #303133;
}

.structural-suggestion {
    font-size: 12px;
    line-height: 1.6;
    color: #909399;
}

.pre-wrap {
    white-space: pre-wrap;
    line-height: 1.8;
    color: #606266;
}

.result-card :deep(.el-alert) {
    margin-bottom: 14px;
}

.short-result {
    display: flex;
    align-items: center;
    gap: 16px;
    flex-wrap: wrap;
    color: #606266;
}

.short-guide {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    padding: 12px 18px;
    margin-bottom: 16px;
    border: 1px solid #e4e7ed;
    border-radius: 10px;
    background: #fff;
}

.short-guide.is-ready {
    border-color: #c2e7b0;
    background: #f0f9eb;
}

.short-guide-text {
    display: flex;
    align-items: baseline;
    gap: 12px;
    flex-wrap: wrap;
    color: #606266;
    font-size: 13px;
}

.short-guide-text strong {
    color: #303133;
    font-size: 14px;
}

.short-result strong {
    color: #303133;
}

.polish-preview {
    margin-top: 14px;
}

.postprocess-list {
    display: grid;
    grid-template-columns: repeat(5, minmax(110px, 1fr));
    gap: 10px;
}

.postprocess-item {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 10px 12px;
    border-radius: 6px;
    background: #f5f7fa;
    color: #606266;
    font-size: 13px;
}

.postprocess-item strong {
    color: #303133;
    white-space: nowrap;
}

.next-chapter-panel {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    margin-top: 16px;
    padding-top: 16px;
    border-top: 1px solid #ebeef5;
}

.next-chapter-copy {
    color: #606266;
    font-size: 13px;
    line-height: 1.7;
}

.next-chapter-copy strong {
    color: #303133;
    font-size: 14px;
}

.next-chapter-copy p {
    margin: 4px 0 0;
}

.next-chapter-actions {
    display: flex;
    flex-shrink: 0;
    gap: 8px;
}

@media (max-width: 1000px) {
    .postprocess-list {
        grid-template-columns: repeat(2, minmax(120px, 1fr));
    }

    .next-chapter-panel {
        align-items: flex-start;
        flex-direction: column;
    }
}

.warning-table {
    margin-top: 12px;
}

.preview-text {
    color: #909399;
    font-size: 12px;
}
</style>