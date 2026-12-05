<template>
    <div class="reader-page" v-loading="loading">
        <div class="page-header">
            <el-button :icon="ArrowLeft" @click="goDetail">小说详情</el-button>
            <div class="title-area">
                <h1>{{ chapter.title || (isShort ? '短篇' : `第${chapter.chapter_number}章`) }}</h1>
                <div class="meta">
                    <el-tag size="small" :type="statusType(chapter.status)">{{ statusText(chapter.status) }}</el-tag>
                    <el-tag v-if="isShort" size="small" type="success">独立短篇</el-tag>
                    <span v-if="!isShort">{{ chapter.volume_title }}</span>
                    <span>{{ isShort ? '全文' : '全章' }} {{ chapter.word_count }} 字<template v-if="isShort && chapter.target_words"> / 目标 {{ chapter.target_words }} 字</template></span>
                </div>
            </div>
            <div class="header-actions">
                <el-button v-if="!isShort" :icon="Tickets" @click="openToc">目录</el-button>
                <el-button v-if="!isShort" :icon="Search" @click="searchVisible = true">搜索</el-button>
                <el-button :icon="DocumentCopy" @click="copyChapter">复制全文</el-button>
                <el-button-group class="font-group">
                    <el-button size="small" @click="changeFont(-1)">A-</el-button>
                    <el-button size="small" @click="changeFont(1)">A+</el-button>
                </el-button-group>
                <el-button type="primary" :icon="Edit" @click="goEditor">编辑本章</el-button>
            </div>
        </div>

        <el-card shadow="never" class="content-card">
            <div v-if="!paragraphs.length" class="empty-content">
                <el-empty description="本章还没有正文">
                    <el-button type="primary" @click="goEditor">去编辑 / AI 生成</el-button>
                </el-empty>
            </div>
            <article v-else ref="articleRef" class="novel-content" :style="{ fontSize: fontSize + 'px' }">
                <p v-for="(para, idx) in paragraphs" :key="idx">{{ para }}</p>
            </article>
        </el-card>

        <el-card v-if="!isShort && chapter.cliffhanger" shadow="never" class="cliffhanger-card">
            <template #header><span>章末悬念</span></template>
            <div class="cliffhanger-text">{{ chapter.cliffhanger }}</div>
        </el-card>

        <div v-if="!isShort" class="chapter-nav">
            <el-button size="large" :disabled="!chapter.prev_chapter_id" @click="goChapter(chapter.prev_chapter_id)">
                ← {{ chapter.prev_chapter_title || '上一章' }}
            </el-button>
            <el-button size="large" @click="openToc">目录</el-button>
            <el-button size="large" :disabled="!chapter.next_chapter_id" @click="goChapter(chapter.next_chapter_id)">
                {{ chapter.next_chapter_title || '下一章' }} →
            </el-button>
        </div>

        <!-- 目录抽屉 -->
        <el-drawer v-if="!isShort" v-model="tocDrawer" title="目录" size="380px">
            <div v-loading="loadingToc" class="toc-drawer">
                <div v-for="vol in toc" :key="vol.volume_id" class="toc-volume">
                    <div class="toc-volume-title">第{{ vol.volume_number }}卷 {{ vol.title }}</div>
                    <div v-for="ch in vol.chapters" :key="ch.chapter_id" class="toc-chapter"
                        :class="{ active: ch.chapter_id === Number(chapterId) }" @click="goChapter(ch.chapter_id)">
                        <span>第{{ ch.chapter_number }}章 {{ ch.title }}</span>
                        <el-tag v-if="ch.status === 'draft'" size="small" type="info">草稿</el-tag>
                    </div>
                </div>
                <el-empty v-if="!loadingToc && !toc.length" description="暂无章节" :image-size="60" />
            </div>
        </el-drawer>

        <ChapterSearchDialog v-if="!isShort" v-model="searchVisible" :novel-id="novelId" @select="goChapter" />
    </div>
</template>

<script setup>
import { ref, computed, nextTick, onMounted, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft, DocumentCopy, Edit, Search, Tickets } from '@element-plus/icons-vue'
import { chapterApi } from '@/api/chapter'
import ChapterSearchDialog from '@/components/ChapterSearchDialog.vue'

const route = useRoute()
const router = useRouter()
const novelId = route.params.novelId
// 目录/上下章切换是同路由换参数，组件会被复用，
// 因此 chapterId 必须跟随路由实时变化，不能用初始化时的一次性快照。
const chapterId = computed(() => route.params.chapterId)

const loading = ref(false)
const chapter = ref({})
const articleRef = ref(null)

const tocDrawer = ref(false)
const loadingToc = ref(false)
const toc = ref([])
const searchVisible = ref(false)

const FONT_KEY = 'novel_reader_font_size'
const fontSize = ref(Number(localStorage.getItem(FONT_KEY)) || 17)

const STATUS_TEXT = { draft: '草稿', outline: '章纲', completed: '已完成', generating: '生成中' }
const STATUS_TYPE = { draft: 'info', outline: 'warning', completed: 'success', generating: 'primary' }
const statusText = (s) => STATUS_TEXT[s] || s || '草稿'
const statusType = (s) => STATUS_TYPE[s] || 'info'

const DIALOGUE_START = /^[「『“‘"]/
// 叙事句合并到约 90 字为一个自然段，避免模型「一句一行」导致全文碎片化
const PARAGRAPH_TARGET = 90

/**
 * 把正文整理成适合阅读/发布的自然段：
 * 1. 空行视为段落分隔
 * 2. 对话行（以引号开头）单独成段
 * 3. 连续的叙事短句合并，直到接近目标字数
 */
function buildParagraphs(raw) {
    const text = (raw || '').replace(/\r\n/g, '\n').trim()
    if (!text) return []

    const paragraphs = []
    const blocks = text.split(/\n\s*\n/)

    for (const block of blocks) {
        const lines = block
            .split('\n')
            .map((line) => line.trim())
            .filter(Boolean)

        let buffer = ''
        const flush = () => {
            if (buffer) {
                paragraphs.push(buffer)
                buffer = ''
            }
        }

        for (const line of lines) {
            if (DIALOGUE_START.test(line)) {
                flush()
                paragraphs.push(line)
                continue
            }
            buffer += line
            if (buffer.length >= PARAGRAPH_TARGET) flush()
        }
        flush()
    }
    return paragraphs
}

const isShort = computed(() => chapter.value.writing_mode === 'short')
const paragraphs = computed(() => buildParagraphs(chapter.value.content))

function changeFont(delta) {
    const next = Math.min(26, Math.max(13, fontSize.value + delta))
    fontSize.value = next
    localStorage.setItem(FONT_KEY, String(next))
}

async function loadChapter() {
    try {
        chapter.value = await chapterApi.get(chapterId.value)
    } catch (e) {
        // 拦截器已提示
    }
}

async function restoreProgress() {
    try {
        const progress = await chapterApi.getReadingProgress(novelId)
        if (progress?.chapter_id !== Number(chapterId.value) || progress.paragraph_position <= 1) return
        await nextTick()
        const target = articleRef.value?.children[progress.paragraph_position - 1]
        if (target) target.scrollIntoView({ block: 'start' })
    } catch (e) {
        // 进度读取失败不影响阅读
    }
}

let saveTimer = 0
function handleScroll() {
    if (saveTimer) return
    saveTimer = setTimeout(() => {
        saveTimer = 0
        saveProgress()
    }, 900)
}

function saveProgress() {
    const el = articleRef.value
    if (!el || !el.children.length) return
    let index = 0
    for (let i = 0; i < el.children.length; i++) {
        if (el.children[i].getBoundingClientRect().bottom > 140) {
            index = i
            break
        }
    }
    chapterApi
        .saveReadingProgress(novelId, Number(chapterId.value), index + 1)
        .catch(() => {})
}

async function copyChapter() {
    const title = chapter.value.title || (isShort.value ? '短篇' : `第${chapter.value.chapter_number}章`)
    const text = `${title}\n\n${paragraphs.value.join('\n\n')}`
    try {
        await navigator.clipboard.writeText(text)
        ElMessage.success('已复制本章（含标题与分段）')
    } catch (e) {
        ElMessage.error('复制失败，请手动选择正文复制')
    }
}

function goChapter(id) {
    if (!id) return
    tocDrawer.value = false
    router.push(`/novels/${novelId}/chapters/${id}`)
}

async function openToc() {
    if (isShort.value) return
    tocDrawer.value = true
    if (toc.value.length) return
    loadingToc.value = true
    try {
        toc.value = await chapterApi.toc(novelId)
    } catch (e) {
        // 拦截器已提示
    } finally {
        loadingToc.value = false
    }
}

function goEditor() {
    router.push(`/novels/${novelId}/chapters/${chapterId.value}/edit`)
}

function goDetail() {
    router.push(`/novels/${novelId}`)
}

async function loadAll() {
    loading.value = true
    try {
        await loadChapter()
        await nextTick()
        await restoreProgress()
    } finally {
        loading.value = false
    }
}

// 同一页面内切换章节时重新加载
watch(
    () => route.params.chapterId,
    async (newId) => {
        if (!newId) return
        window.scrollTo({ top: 0 })
        await loadAll()
    }
)

onMounted(async () => {
    await loadAll()
    window.addEventListener('scroll', handleScroll, { passive: true })
})

onBeforeUnmount(() => {
    window.removeEventListener('scroll', handleScroll)
    if (saveTimer) clearTimeout(saveTimer)
})
</script>

<style scoped>
.reader-page {
    padding: 24px 24px 60px;
    min-height: calc(100vh - 56px);
}

.page-header {
    display: flex;
    align-items: center;
    gap: 16px;
    margin-bottom: 20px;
    flex-wrap: wrap;
}

.title-area {
    flex: 1;
    min-width: 220px;
}

.title-area h1 {
    margin: 0 0 6px;
    font-size: 22px;
}

.meta {
    display: flex;
    gap: 12px;
    align-items: center;
    font-size: 13px;
    color: #909399;
}

.header-actions {
    display: flex;
    gap: 10px;
    align-items: center;
    flex-wrap: wrap;
}

.font-group {
    margin-left: 2px;
}

.content-card {
    background: #fff;
}

.novel-content {
    max-width: 760px;
    margin: 0 auto;
    padding: 24px 0 40px;
    line-height: 2;
    color: #2c2c2c;
    font-family: 'Songti SC', 'SimSun', 'PingFang SC', 'Microsoft YaHei', serif;
    letter-spacing: 0.3px;
    text-align: justify;
}

.novel-content p {
    margin: 0 0 1.1em;
    text-indent: 2em;
    scroll-margin-top: 90px;
}

.empty-content {
    padding: 40px 0;
}

.cliffhanger-card {
    margin-top: 16px;
    background: #fff;
}

.cliffhanger-text {
    color: #606266;
    line-height: 1.8;
}

.chapter-nav {
    display: flex;
    justify-content: space-between;
    gap: 12px;
    margin-top: 24px;
}

.toc-drawer {
    min-height: 120px;
}

.toc-volume {
    margin-bottom: 16px;
}

.toc-volume-title {
    font-size: 14px;
    font-weight: 600;
    color: #303133;
    padding-bottom: 6px;
    border-bottom: 1px solid #f2f3f5;
    margin-bottom: 4px;
}

.toc-chapter {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 8px 10px;
    border-radius: 6px;
    font-size: 13px;
    color: #606266;
    cursor: pointer;
}

.toc-chapter:hover {
    background-color: #f5f7fa;
}

.toc-chapter.active {
    background-color: #ecf5ff;
    color: #409eff;
    font-weight: 600;
}
</style>
