<template>
    <div class="inspiration-page">
        <div class="page-header">
            <div>
                <h1>灵感</h1>
                <p class="subtitle">从晋江、番茄、豆瓣榜单提炼热门题材，再生成可直接开书的创意方向</p>
            </div>
            <el-button :icon="Refresh" :loading="trendLoading" @click="refreshTrends">刷新榜单</el-button>
        </div>

        <el-card v-loading="trendLoading" shadow="never" class="trend-card">
            <div class="section-head">
                <h2>榜单热门题材</h2>
                <span class="muted">{{ updateText }}</span>
            </div>
            <div v-if="trends.hot_genres.length" class="genre-chips">
                <el-tooltip v-for="g in trends.hot_genres" :key="g.key" placement="top" :content="genreTip(g)">
                    <button type="button" class="genre-chip" :class="{ active: g.key === activeGenre }"
                        @click="selectGenre(g.key)">
                        {{ g.name }}
                        <span class="chip-count">{{ g.count }}</span>
                    </button>
                </el-tooltip>
            </div>
            <el-empty v-else description="暂无榜单数据，点击右上角刷新" :image-size="72" />

            <div v-if="trends.sources.length" class="source-rows">
                <el-tooltip v-for="s in trends.sources" :key="s.key" placement="top" :content="rankTip(s)">
                    <span class="source-item" :class="{ failed: !s.ok }">
                        {{ s.name }} · {{ s.unit === '分类' ? s.count : (s.ranks || []).length }} 个{{ s.unit || '榜' }} · {{ s.count }} 条
                        <em v-if="failedRanks(s).length">（{{ failedRanks(s).length }} 榜失败）</em>
                    </span>
                </el-tooltip>
            </div>

            <div v-if="activeGenreData" class="trend-detail">
                <div v-if="activeGenreData.samples.length" class="detail-row">
                    <span class="muted">
                        {{ activeGenreData.sample_kind === 'book'
                            ? `代表作品（${activeGenreData.book_count} 本上榜书）`
                            : '分类信号（该题材暂无具体书名）' }}
                    </span>
                    <el-tag v-for="s in activeGenreData.samples" :key="s" size="small" type="info" effect="plain">
                        {{ s }}
                    </el-tag>
                </div>
                <div v-if="trends.hot_tags.length" class="detail-row">
                    <span class="muted">其他热词</span>
                    <el-tooltip v-for="t in trends.hot_tags" :key="t.name" placement="top" :content="tagTip(t)">
                        <el-tag size="small" effect="plain">{{ t.name }} · {{ t.count }}</el-tag>
                    </el-tooltip>
                </div>
                <div class="detail-actions">
                    <el-button link type="primary" @click="openBookDialog('')">
                        查看全部 {{ (trends.books || []).length }} 本上榜书
                    </el-button>
                    <el-button v-if="activeGenreData" link type="primary" @click="openBookDialog(activeGenreData.key)">
                        只看{{ activeGenreData.name }}
                    </el-button>
                </div>
            </div>
        </el-card>

        <div class="section-head idea-head">
            <div>
                <h2>{{ activeGenreName }} · 创意方向</h2>
                <p class="muted idea-sub">换一批会在同一题材下重新组合，每张卡片都能直接带入新建小说</p>
            </div>
            <el-button :icon="RefreshRight" :loading="cardLoading" @click="nextBatch">换一批</el-button>
        </div>

        <div v-loading="cardLoading" class="idea-grid">
            <el-card v-for="(card, index) in cards" :key="index" shadow="hover" class="idea-card">
                <div class="idea-top">
                    <h3 class="idea-title">{{ card.title }}</h3>
                    <el-tag size="small" type="danger">{{ card.genre_name }}</el-tag>
                </div>
                <p class="idea-hook">{{ card.hook }}</p>
                <div class="idea-fields">
                    <div class="field"><span class="field-label">主角</span><span>{{ card.role }}</span></div>
                    <div class="field"><span class="field-label">核心冲突</span><span>{{ card.conflict }}</span></div>
                    <div class="field"><span class="field-label">开篇场景</span><span>{{ card.opening }}</span></div>
                </div>
                <div class="idea-tags">
                    <el-tag v-for="tag in card.tags" :key="tag" size="small" effect="plain">{{ tag }}</el-tag>
                </div>
                <div class="idea-foot">
                    <span class="muted pace">{{ card.pace }}</span>
                    <el-button type="primary" plain size="small" @click="useInspiration(card)">用这个方向开书</el-button>
                </div>
            </el-card>
            <el-card v-if="!cardLoading && !cards.length" shadow="never" class="idea-empty">
                <el-empty description="暂时没有灵感卡片，点击「换一批」再试试" :image-size="72" />
            </el-card>
        </div>

        <el-dialog v-model="bookDialogVisible" title="上榜书目" width="760px" top="8vh">
            <div class="book-toolbar">
                <el-select v-model="bookGenreFilter" size="small" style="width: 210px">
                    <el-option v-for="opt in bookFilterOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
                </el-select>
                <span class="muted">
                    共 {{ bookRows.length }} 本 · 来自 {{ trends.sources.map((s) => s.name).join('、') }}
                </span>
            </div>
            <el-table :data="bookRows" size="small" height="460">
                <el-table-column type="index" label="#" width="52" />
                <el-table-column prop="title" label="书名" min-width="200" show-overflow-tooltip />
                <el-table-column label="题材" width="96">
                    <template #default="{ row }">
                        <el-tag v-if="row.genre_name" size="small" effect="plain">{{ row.genre_name }}</el-tag>
                        <span v-else class="muted">未归类</span>
                    </template>
                </el-table-column>
                <el-table-column prop="source" label="来源" width="110" />
                <el-table-column prop="rank" label="榜单" width="130" show-overflow-tooltip />
            </el-table>
            <template #footer>
                <span class="muted">榜单只公开各站前 10 名左右，书目数量以来源实际榜单为准</span>
            </template>
        </el-dialog>
    </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Refresh, RefreshRight } from '@element-plus/icons-vue'
import { novelApi } from '@/api/novel'

const router = useRouter()

const trends = ref({ hot_genres: [], hot_tags: [], sources: [], books: [], updated_at: '', stale: false })
const trendLoading = ref(false)
const bookDialogVisible = ref(false)
const bookGenreFilter = ref('')
const cards = ref([])
const cardLoading = ref(false)
const activeGenre = ref('xuanhuan')
const seed = ref(0)
// 用户手动选过题材后，刷新榜单不再自动跳到榜首
const genreTouched = ref(false)

const activeGenreData = computed(
    () => trends.value.hot_genres.find((g) => g.key === activeGenre.value) || null
)
const activeGenreName = computed(
    () => activeGenreData.value?.name || cards.value[0]?.genre_name || '玄幻'
)
const updateText = computed(() => {
    if (!trends.value.updated_at) return '每日 04:00 自动更新'
    const stale = trends.value.stale ? '（网络异常，展示缓存数据）' : ''
    return `每日 04:00 自动更新 · 更新于 ${trends.value.updated_at}${stale}`
})
const bookRows = computed(() => {
    const books = trends.value.books || []
    if (!bookGenreFilter.value) return books
    return books.filter((book) => book.genre === bookGenreFilter.value)
})
const bookFilterOptions = computed(() => [
    { value: '', label: `全部题材（${(trends.value.books || []).length} 本）` },
    ...trends.value.hot_genres.map((g) => ({
        value: g.key,
        label: `${g.name}（${(trends.value.books || []).filter((b) => b.genre === g.key).length} 本）`
    }))
])

function openBookDialog(genreKey = '') {
    bookGenreFilter.value = genreKey
    bookDialogVisible.value = true
}

function failedRanks(source) {
    return (source.ranks || []).filter((rank) => !rank.ok)
}

function rankTip(source) {
    const lines = (source.ranks || []).map((rank) => `${rank.name}：${rank.ok ? `${rank.count} 条` : '抓取失败'}`)
    return lines.join('；') || '暂无榜单'
}

async function loadTrends(refresh = false) {
    if (trendLoading.value) return false
    trendLoading.value = true
    try {
        const data = await novelApi.genreTrends(refresh)
        trends.value = {
            ...trends.value,
            ...data,
            hot_genres: data.hot_genres || [],
            hot_tags: data.hot_tags || [],
            books: data.books || []
        }
        const genres = trends.value.hot_genres
        if (!genres.length) return false
        const exists = genres.some((g) => g.key === activeGenre.value)
        if (!genreTouched.value || !exists) {
            activeGenre.value = genres[0].key
            seed.value = 0
            return true
        }
        return false
    } catch (e) {
        // 错误已在拦截器中处理
        return false
    } finally {
        trendLoading.value = false
    }
}

async function refreshTrends() {
    const changed = await loadTrends(true)
    if (changed) loadCards()
}

async function loadCards() {
    if (cardLoading.value) return
    cardLoading.value = true
    try {
        const data = await novelApi.inspirations(activeGenre.value, seed.value)
        cards.value = data.cards || []
    } catch (e) {
        // 错误已在拦截器中处理
    } finally {
        cardLoading.value = false
    }
}

function selectGenre(key) {
    if (key === activeGenre.value) return
    genreTouched.value = true
    activeGenre.value = key
    seed.value = 0
    loadCards()
}

function nextBatch() {
    seed.value += 1
    loadCards()
}

function genreTip(genre) {
    const percent = Math.round((genre.ratio || 0) * 100)
    const platforms = (genre.platforms || []).join('、')
    const samples = (genre.samples || []).join('、')
    return [
        `榜单占比 ${percent}%`,
        genre.book_count ? `${genre.book_count} 本具体书目` : '',
        platforms ? `来源：${platforms}` : '',
        samples ? `代表：${samples}` : ''
    ].filter(Boolean).join('；')
}

function tagTip(tag) {
    const platforms = (tag.platforms || []).join('、')
    return `榜单命中 ${tag.count} 次${platforms ? `；来源：${platforms}` : ''}，未归入预设题材，可作自定义标签使用`
}

function useInspiration(card) {
    const idea = {
        title: card.title,
        genre: card.genre,
        custom_tags: card.tags || [],
        setting: [
            `【核心钩子】${card.hook}`,
            `【主角】${card.role}`,
            `【核心冲突】${card.conflict}`,
            `【开篇场景】${card.opening}`,
            `【叙事节奏】${card.pace}`
        ].join('\n')
    }
    sessionStorage.setItem('novel_inspiration', JSON.stringify(idea))
    ElMessage.success('已带入灵感，确认标题后即可创建')
    router.push('/novels')
}

onMounted(async () => {
    await loadTrends()
    await loadCards()
})
</script>

<style scoped>
.inspiration-page {
    padding: 24px 24px 40px;
    min-height: calc(100vh - 56px);
}

.page-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 16px;
    margin-bottom: 20px;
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

.muted {
    font-size: 12px;
    color: #909399;
}

.section-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
    flex-wrap: wrap;
}

.section-head h2 {
    margin: 0;
    font-size: 17px;
    color: #303133;
}

.trend-card {
    margin-bottom: 24px;
}

.genre-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    margin-top: 14px;
}

.genre-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 14px;
    border: 1px solid #dcdfe6;
    border-radius: 999px;
    background: #fff;
    color: #606266;
    font-size: 14px;
    cursor: pointer;
    transition: all 0.15s;
}

.genre-chip:hover {
    color: #409eff;
    border-color: #409eff;
}

.genre-chip.active {
    color: #fff;
    border-color: #409eff;
    background: #409eff;
}

.chip-count {
    font-size: 12px;
    opacity: 0.75;
}

.trend-detail {
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-top: 16px;
    padding-top: 14px;
    border-top: 1px dashed #ebeef5;
}

.source-rows {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 14px;
}

.source-item {
    padding: 4px 10px;
    border-radius: 6px;
    background: #f4f6f9;
    font-size: 12px;
    color: #606266;
    cursor: default;
}

.source-item.failed {
    background: #fef0f0;
    color: #f56c6c;
}

.source-item em {
    font-style: normal;
}

.detail-actions {
    display: flex;
    gap: 4px;
}

.book-toolbar {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 12px;
}

.detail-row {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
}

.idea-head {
    margin-bottom: 14px;
}

.idea-sub {
    margin: 6px 0 0;
}

.idea-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
    gap: 18px;
    min-height: 180px;
}

.idea-card {
    display: flex;
    flex-direction: column;
}

.idea-card :deep(.el-card__body) {
    display: flex;
    flex-direction: column;
    height: 100%;
    box-sizing: border-box;
}

.idea-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
}

.idea-title {
    margin: 0;
    font-size: 18px;
    color: #303133;
}

.idea-hook {
    margin: 12px 0;
    padding: 10px 12px;
    border-radius: 8px;
    background: #f6f8fb;
    font-size: 13px;
    line-height: 1.7;
    color: #4b5563;
}

.idea-fields {
    display: flex;
    flex-direction: column;
    gap: 8px;
    flex: 1;
}

.field {
    display: flex;
    gap: 10px;
    font-size: 13px;
    line-height: 1.7;
    color: #606266;
}

.field-label {
    flex: 0 0 60px;
    color: #909399;
}

.idea-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 12px;
}

.idea-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-top: 14px;
    padding-top: 12px;
    border-top: 1px solid #f2f3f5;
}

.pace {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
}

.idea-empty {
    grid-column: 1 / -1;
}
</style>
