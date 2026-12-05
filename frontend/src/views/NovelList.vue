<template>
    <div class="novel-list-page">
        <div class="page-header">
            <div>
                <h1>小说库</h1>
                <p class="subtitle">选择一本小说，查看简介与目录，或继续你的阅读</p>
            </div>
            <div class="header-actions">
                <el-input v-model="keyword" placeholder="搜索书名 / 设定 / 总纲" clearable :prefix-icon="Search"
                    style="width: 220px" />
                <el-button type="primary" :icon="Plus" @click="showCreateDialog = true">新建小说</el-button>
            </div>
        </div>

        <div v-loading="loading" class="novel-grid">
            <el-card v-for="novel in novels" :key="novel.id" shadow="hover" class="novel-card"
                @click="goToDetail(novel.id)">
                <div class="card-cover">
                    <span class="cover-char">{{ coverChar(novel.title) }}</span>
                </div>
                <div class="card-body">
                    <h2 class="card-title">{{ novel.title }}</h2>
                    <div v-if="novel.genre_name || novel.custom_tags?.length" class="card-genres">
                        <el-tag v-if="novel.genre_name" size="small" type="danger">{{ novel.genre_name }}</el-tag>
                        <el-tag v-for="g in novel.sub_genre_names" :key="g" size="small" type="warning">{{ g }}</el-tag>
                        <el-tag v-for="t in novel.custom_tags" :key="t" size="small" type="info">{{ t }}</el-tag>
                    </div>
                    <p class="card-summary">{{ novel.summary || (novel.writing_mode === 'short' ? '还没有简介，进入详情补充创意与短篇大纲。' : '还没有简介，进入详情补充世界观与主线总纲。') }}</p>
                    <div class="card-meta">
                        <template v-if="novel.writing_mode === 'short'">
                            <el-tag size="small" type="success">短篇</el-tag>
                            <span>目标 {{ novel.target_words }} 字</span>
                        </template>
                        <template v-else>
                            <span>{{ novel.volume_count }} 卷</span>
                            <span>{{ novel.chapter_count }} 章</span>
                            <span v-if="novel.target_words">目标约 {{ Math.round(novel.target_words / 10000) }} 万字</span>
                        </template>
                        <span>创建于 {{ formatDate(novel.created_at) }}</span>
                    </div>
                </div>
                <div class="card-footer" @click.stop>
                    <el-button type="primary" @click="goToDetail(novel.id)">打开详情</el-button>
                    <el-button :icon="Reading" @click="continueReading(novel)">阅读</el-button>
                    <el-popconfirm title="确定删除该小说及其所有数据？此操作不可撤销！" confirm-button-text="确认删除"
                        cancel-button-text="取消" @confirm="handleDelete(novel.id)">
                        <template #reference>
                            <el-button type="danger" plain :icon="Delete" />
                        </template>
                    </el-popconfirm>
                </div>
            </el-card>

            <el-card v-if="!loading && !novels.length" shadow="never" class="empty-card">
                <el-empty :description="keyword ? '没有匹配的小说' : '还没有小说，先创建一本吧'">
                    <el-button v-if="!keyword" type="primary" @click="showCreateDialog = true">新建小说</el-button>
                </el-empty>
            </el-card>
        </div>

        <!-- 新建小说弹窗 -->
        <el-dialog v-model="showCreateDialog" title="新建小说" width="min(640px, 92vw)" :close-on-click-modal="false"
            class="create-novel-dialog" top="6vh">
            <el-form :model="createForm" label-width="96px" label-position="right">
                <el-form-item label="小说标题" required>
                    <el-input v-model="createForm.title" placeholder="请输入小说标题" maxlength="60" show-word-limit />
                </el-form-item>
                <el-form-item label="作品模式" required>
                    <el-radio-group v-model="createForm.writing_mode">
                        <el-radio-button value="long">长篇小说</el-radio-button>
                        <el-radio-button value="short">独立短篇</el-radio-button>
                    </el-radio-group>
                </el-form-item>
                <el-form-item v-if="createForm.writing_mode === 'short'" label="目标字数" required>
                    <el-input-number v-model="createForm.target_words" :min="3000" :max="20000" :step="1000"
                        style="width: 200px" />
                    <span class="form-hint">建议 1.5 万字左右，系统按 3–4 段连贯生成完整短篇</span>
                </el-form-item>
                <el-form-item v-if="createForm.writing_mode === 'long'" label="全书目标字数">
                    <el-input-number v-model="createForm.target_words" :min="100000" :max="3000000"
                        :step="100000" step-strictly style="width: 200px" />
                    <span class="form-hint">默认约 100 万字，决定分卷数与总章数（单章约 2700 字）</span>
                </el-form-item>
                <el-form-item label="主题材">
                    <el-select v-model="createForm.genre" filterable allow-create default-first-option
                        placeholder="选择或输入，如：同人、克苏鲁" clearable style="width: 100%">
                        <el-option v-for="g in genreLibrary" :key="g.key" :label="g.name" :value="g.key">
                            <div class="genre-option">
                                <span class="genre-name">{{ g.name }}</span>
                                <span class="genre-desc">{{ g.description }}</span>
                            </div>
                        </el-option>
                    </el-select>
                </el-form-item>
                <el-form-item label="次题材">
                    <el-select v-model="createForm.sub_genres" multiple collapse-tags placeholder="可选，只做局部点缀"
                        style="width: 100%">
                        <el-option v-for="g in subGenreOptions" :key="g.key" :label="g.name" :value="g.key" />
                    </el-select>
                </el-form-item>
                <el-form-item label="自定义题材">
                    <el-select v-model="createForm.custom_tags" multiple filterable allow-create default-first-option
                        placeholder="输入后回车添加，如：后悔文、规则怪谈" style="width: 100%" />
                </el-form-item>
                <el-form-item label="创意简介">
                    <el-input v-model="createForm.setting" type="textarea" :rows="4"
                        placeholder="简单描述故事核心创意、主角处境或世界观背景（选填）" maxlength="800"
                        show-word-limit />
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="showCreateDialog = false">取消</el-button>
                <el-button type="primary" :loading="creating" @click="handleCreate">创建小说</el-button>
            </template>
        </el-dialog>
    </div>
</template>

<script setup>
import { ref, onMounted, watch, onBeforeUnmount, computed } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Plus, Reading, Search, Delete } from '@element-plus/icons-vue'
import { novelApi } from '@/api/novel'
import { chapterApi } from '@/api/chapter'
import { formatDate, coverChar } from '@/utils/format'

const router = useRouter()

const novels = ref([])
const keyword = ref('')
const loading = ref(false)
const showCreateDialog = ref(false)
const creating = ref(false)
const createForm = ref({
    title: '', setting: '', genre: '', sub_genres: [], custom_tags: [],
    writing_mode: 'long', target_words: 1000000
})
// 长篇目标字数默认约 100 万，短篇默认 6000；切换模式时给出对应默认值
watch(() => createForm.value.writing_mode, (mode) => {
    const words = createForm.value.target_words
    if (mode === 'short' && (!words || words > 20000)) {
        createForm.value.target_words = 6000
    } else if (mode === 'long' && (!words || words < 100000)) {
        createForm.value.target_words = 1000000
    }
})
const genreLibrary = ref([])
const subGenreOptions = computed(() => genreLibrary.value.filter((g) => g.key !== createForm.value.genre))
let searchTimer = 0

async function loadNovels() {
    loading.value = true
    try {
        novels.value = await novelApi.list(keyword.value.trim())
    } catch (e) {
        // 错误已在拦截器中处理
    } finally {
        loading.value = false
    }
}

async function loadGenres() {
    try {
        genreLibrary.value = await novelApi.genres()
    } catch (e) {
        // 题材库加载失败不影响新建小说
    }
}

// 从灵感页带入的创意方向：打开新建弹窗并预填标题、题材与简介
function applyPendingInspiration() {
    const raw = sessionStorage.getItem('novel_inspiration')
    if (!raw) return
    sessionStorage.removeItem('novel_inspiration')
    try {
        const idea = JSON.parse(raw)
        createForm.value = {
            ...createForm.value,
            title: idea.title || '',
            genre: idea.genre || '',
            custom_tags: Array.isArray(idea.custom_tags) ? idea.custom_tags : [],
            setting: idea.setting || ''
        }
        showCreateDialog.value = true
    } catch (e) {
        // 数据损坏时忽略，不影响正常新建
    }
}

// 搜索走后端（按标题/简介/总纲匹配），输入防抖
watch(keyword, () => {
    if (searchTimer) clearTimeout(searchTimer)
    searchTimer = setTimeout(() => {
        searchTimer = 0
        loadNovels()
    }, 350)
})

onBeforeUnmount(() => {
    if (searchTimer) clearTimeout(searchTimer)
})

async function handleCreate() {
    if (!createForm.value.title.trim()) {
        ElMessage.warning('标题不能为空')
        return
    }
    creating.value = true
    try {
        const result = await novelApi.create({
            title: createForm.value.title.trim(),
            setting: createForm.value.setting.trim(),
            genre: createForm.value.genre || '',
            sub_genres: createForm.value.sub_genres || [],
            custom_tags: createForm.value.custom_tags || [],
            writing_mode: createForm.value.writing_mode,
            target_words: createForm.value.target_words
        })
        ElMessage.success('创建成功')
        showCreateDialog.value = false
        createForm.value = {
            title: '', setting: '', genre: '', sub_genres: [], custom_tags: [],
            writing_mode: 'long', target_words: 1000000
        }
        router.push(`/novels/${result.id}`)
    } catch (e) {
        // 错误已在拦截器中处理
    } finally {
        creating.value = false
    }
}

async function handleDelete(id) {
    try {
        await novelApi.remove(id)
        ElMessage.success('删除成功')
        await loadNovels()
    } catch (e) {
        // 错误已在拦截器中处理
    }
}

function goToDetail(id) {
    router.push(`/novels/${id}`)
}

/** 从卡片直接开始阅读：优先读进度章节，否则读第一章 */
async function continueReading(novel) {
    if (novel.writing_mode === 'short') {
        try {
            const detail = await novelApi.get(novel.id)
            if (detail.content_chapter_id) {
                router.push(`/novels/${novel.id}/chapters/${detail.content_chapter_id}`)
                return
            }
        } catch (e) {
            // 详情异常时返回作品页展示具体状态
        }
        goToDetail(novel.id)
        return
    }
    if (!novel.chapter_count) {
        ElMessage.info('这本小说还没有章节，先去目录创建或生成吧')
        goToDetail(novel.id)
        return
    }
    try {
        const [progress, toc] = await Promise.all([
            chapterApi.getReadingProgress(novel.id).catch(() => null),
            chapterApi.toc(novel.id)
        ])
        const allChapters = (toc || []).flatMap((v) => v.chapters)
        const target =
            allChapters.find((c) => c.chapter_id === progress?.chapter_id) || allChapters[0]
        if (target) {
            router.push(`/novels/${novel.id}/chapters/${target.chapter_id}`)
        } else {
            goToDetail(novel.id)
        }
    } catch (e) {
        goToDetail(novel.id)
    }
}

onMounted(() => {
    loadNovels()
    loadGenres()
    applyPendingInspiration()
})
</script>

<style scoped>
/* 弹窗被 teleport 到 body，需用 :global 才能命中；限制表单区高度，保证底部按钮始终可见 */
:global(.create-novel-dialog .el-dialog__body) {
    max-height: calc(100vh - 220px);
    overflow-y: auto;
    padding-top: 8px;
}

:global(.create-novel-dialog .el-form-item) {
    margin-bottom: 16px;
}

:global(.create-novel-dialog .form-hint) {
    display: block;
    margin: 4px 0 0;
    line-height: 1.5;
}

.novel-list-page {
    padding: 24px 24px 40px;
    min-height: calc(100vh - 56px);
}

.page-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 16px;
    margin-bottom: 24px;
    flex-wrap: wrap;
}

.page-header h1 {
    margin: 0;
    font-size: 26px;
    color: #303133;
}

.subtitle {
    margin: 6px 0 0;
    font-size: 13px;
    color: #909399;
}

.header-actions {
    display: flex;
    gap: 12px;
    align-items: center;
}

.novel-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
    gap: 20px;
    min-height: 200px;
}

.novel-card {
    cursor: pointer;
    border-radius: 10px;
    transition: transform 0.15s, box-shadow 0.15s;
}

.novel-card:hover {
    transform: translateY(-2px);
}

.novel-card :deep(.el-card__body) {
    padding: 0;
}

.card-cover {
    height: 96px;
    display: flex;
    align-items: center;
    justify-content: center;
    background: linear-gradient(135deg, #409eff 0%, #6a5acd 100%);
}

.cover-char {
    font-size: 42px;
    font-weight: 700;
    color: #fff;
    opacity: 0.9;
}

.card-body {
    padding: 16px 18px 10px;
}

.card-title {
    margin: 0 0 8px;
    font-size: 18px;
    line-height: 1.4;
    color: #303133;
    height: 50px;
    overflow: hidden;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    word-break: break-all;
}

.card-summary {
    margin: 0 0 12px;
    font-size: 13px;
    line-height: 1.7;
    color: #909399;
    height: 44px;
    overflow: hidden;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
}

.card-genres {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    margin-bottom: 8px;
}

.card-meta {
    display: flex;
    gap: 14px;
    font-size: 12px;
    color: #b1b3b8;
    flex-wrap: wrap;
}

.form-hint {
    margin-left: 12px;
    color: #909399;
    font-size: 12px;
}

.genre-option {
    display: flex;
    align-items: center;
    gap: 10px;
    overflow: hidden;
}

.genre-name {
    flex: 0 0 auto;
    font-weight: 500;
}

.genre-desc {
    flex: 1 1 auto;
    min-width: 0;
    font-size: 12px;
    color: #909399;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.card-footer {
    display: flex;
    gap: 8px;
    padding: 12px 18px 16px;
    border-top: 1px solid #f2f3f5;
    margin-top: 6px;
}

.empty-card {
    grid-column: 1 / -1;
}
</style>