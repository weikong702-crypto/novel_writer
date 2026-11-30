<template>
    <div class="novel-detail-page" v-loading="loading">
        <NovelNav :novel-id="novelId" active="detail" :writing-mode="novel.writing_mode"
            :content-chapter-id="novel.content_chapter_id" />

        <!-- 小说信息 -->
        <el-card shadow="never" class="hero-card">
            <div class="hero">
                <div class="cover">
                    <span class="cover-char">{{ coverChar(novel.title) }}</span>
                </div>
                <div class="hero-main">
                    <h1>{{ novel.title || '加载中...' }}</h1>
                    <p class="hero-summary">
                        {{ novel.summary || (isShort ? '还没有简介，可在下方补充创意、人物与短篇大纲。' : '还没有简介，可在下方补充世界观设定与主线总纲。') }}
                    </p>
                    <div class="hero-meta">
                        <template v-if="isShort">
                            <el-tag size="small" type="success">独立短篇</el-tag>
                            <el-tag size="small" type="info">目标 {{ novel.target_words }} 字</el-tag>
                        </template>
                        <template v-else>
                            <el-tag size="small" type="info">{{ volumes.length }} 卷</el-tag>
                            <el-tag size="small" type="info">{{ chapterCount }} 章</el-tag>
                        </template>
                        <span>更新时间：{{ formatDate(novel.updated_at) }}</span>
                    </div>
                    <div class="hero-actions">
                        <el-button type="primary" :icon="Reading" :disabled="!canRead" @click="startReading">
                            {{ hasProgress ? '继续阅读' : '开始阅读' }}
                        </el-button>
                        <el-button v-if="isShort" type="success" :disabled="!novel.content_chapter_id"
                            @click="goContent">进入正文</el-button>
                        <el-button :icon="Download" @click="handleDownload">下载 TXT</el-button>
                        <el-button v-if="!isShort" :icon="Search" :disabled="!chapterCount" @click="searchVisible = true">搜索全书</el-button>
                        <el-button v-if="!isShort" :icon="FolderOpened" @click="goVolumes">管理目录</el-button>
                        <el-button v-if="!isShort" :icon="User" @click="router.push(`/novels/${novelId}/characters`)">角色</el-button>
                        <el-button v-if="!isShort" :icon="Aim" @click="router.push(`/novels/${novelId}/foreshadows`)">伏笔</el-button>
                        <el-button v-if="!isShort" :icon="VideoPlay" @click="router.push(`/novels/${novelId}/pipeline`)">整卷生成</el-button>
                    </div>
                </div>
            </div>
        </el-card>

        <el-tabs v-model="activeTab" class="detail-tabs">
            <!-- 详情 / 设定 -->
            <el-tab-pane :label="isShort ? '创意、设定与短篇大纲' : '设定与总纲'" name="detail">
                <el-card shadow="never" class="box-card">
                    <template #header>
                        <div class="card-header">
                            <span>题材设定</span>
                            <div class="header-actions">
                                <el-button type="primary" :disabled="!!streamingField" @click="handleSaveGenre">
                                    保存题材
                                </el-button>
                            </div>
                        </div>
                    </template>
                    <el-form label-width="90px">
                        <el-form-item label="主题材">
                            <el-select v-model="novel.genre" filterable allow-create default-first-option
                                placeholder="选择或输入自定义题材，如：同人" clearable style="width: 320px">
                                <el-option v-for="g in genreLibrary" :key="g.key"
                                    :label="`${g.name} · ${g.description}`" :value="g.key" />
                            </el-select>
                        </el-form-item>
                        <el-form-item label="次题材">
                            <el-select v-model="novel.sub_genres" multiple collapse-tags placeholder="只做局部点缀"
                                style="width: 420px">
                                <el-option v-for="g in subGenreOptions" :key="g.key" :label="g.name" :value="g.key" />
                            </el-select>
                        </el-form-item>
                        <el-form-item label="自定义题材">
                            <el-select v-model="novel.custom_tags" multiple filterable allow-create
                                default-first-option placeholder="输入后回车添加" style="width: 420px" />
                        </el-form-item>
                    </el-form>
                    <div class="genre-hint">
                        主题材决定世界观与叙事节奏；次题材最多影响 1-2 个元素，发生冲突时以主题材为准。
                    </div>
                </el-card>

                <el-card shadow="never" class="box-card">
                    <template #header>
                        <div class="card-header">
                            <span>主角与重要人物（可选）</span>
                            <div class="header-actions">
                                <el-button type="primary" :disabled="!!streamingField" @click="handleSaveCast">
                                    保存人物设定
                                </el-button>
                            </div>
                        </div>
                    </template>
                    <el-form label-width="96px" class="cast-form">
                        <el-row :gutter="16">
                            <el-col :span="8">
                                <el-form-item label="主角姓名">
                                    <el-input v-model="novel.protagonist.name" placeholder="如：林舟" />
                                </el-form-item>
                            </el-col>
                            <el-col :span="8">
                                <el-form-item label="性别">
                                    <el-select v-model="novel.protagonist.gender" clearable placeholder="可选"
                                        style="width: 100%">
                                        <el-option v-for="opt in genderOptions" :key="opt.value" :label="opt.label"
                                            :value="opt.value" />
                                    </el-select>
                                </el-form-item>
                            </el-col>
                            <el-col :span="8">
                                <el-form-item label="年龄">
                                    <el-input v-model="novel.protagonist.age" placeholder="如：17" />
                                </el-form-item>
                            </el-col>
                        </el-row>
                        <el-row :gutter="16">
                            <el-col :span="12">
                                <el-form-item label="身份/职业">
                                    <el-input v-model="novel.protagonist.identity" placeholder="如：铁匠之子、剑修" />
                                </el-form-item>
                            </el-col>
                            <el-col :span="12">
                                <el-form-item label="能力/金手指">
                                    <el-input v-model="novel.protagonist.abilities" placeholder="如：能听见剑鸣" />
                                </el-form-item>
                            </el-col>
                        </el-row>
                        <el-row :gutter="16">
                            <el-col :span="12">
                                <el-form-item label="外貌">
                                    <el-input v-model="novel.protagonist.appearance" placeholder="外形特征、标志性装扮" />
                                </el-form-item>
                            </el-col>
                            <el-col :span="12">
                                <el-form-item label="性格">
                                    <el-input v-model="novel.protagonist.personality" placeholder="如：沉默寡言、认死理" />
                                </el-form-item>
                            </el-col>
                        </el-row>
                        <el-form-item label="目标/动机">
                            <el-input v-model="novel.protagonist.goal" placeholder="主角最想达成的事，驱动全文的核心欲望" />
                        </el-form-item>
                        <el-form-item label="背景">
                            <el-input v-model="novel.protagonist.background" type="textarea" :rows="2"
                                placeholder="出身、经历、与世界的关联" />
                        </el-form-item>
                        <el-form-item label="补充">
                            <el-input v-model="novel.protagonist.notes" type="textarea" :rows="2"
                                placeholder="口癖、习惯、禁忌等" />
                        </el-form-item>
                    </el-form>

                    <div class="cast-divider">重要人物（可留空）</div>
                    <div v-for="(c, idx) in novel.key_characters" :key="idx" class="key-char-row">
                        <el-input v-model="c.name" placeholder="姓名" style="width: 110px" />
                        <el-input v-model="c.role" placeholder="定位" style="width: 120px" />
                        <el-select v-model="c.gender" clearable placeholder="性别" style="width: 90px">
                            <el-option v-for="opt in genderOptions" :key="opt.value" :label="opt.label"
                                :value="opt.value" />
                        </el-select>
                        <el-input v-model="c.relation" placeholder="与主角关系" style="width: 140px" />
                        <el-input v-model="c.personality" placeholder="性格" style="width: 140px" />
                        <el-input v-model="c.notes" placeholder="补充" style="width: 140px" />
                        <el-button type="danger" plain size="small" @click="removeKeyCharacter(idx)">删除</el-button>
                    </div>
                    <el-button size="small" :icon="Plus" @click="addKeyCharacter">添加重要人物</el-button>
                    <div class="genre-hint">
                        这些设定会注入总纲、卷纲、章纲和正文生成；全部留空则不生效。
                    </div>
                </el-card>

                <el-card shadow="never" class="box-card">
                    <template #header>
                        <div class="card-header">
                            <span>世界观设定</span>
                            <div class="header-actions">
                                <ModelSelector ref="modelSelectorRef" />
                                <span v-if="polishingSetting" class="stream-hint">正在结合人物与总纲调整…</span>
                                <el-button type="success" :loading="polishingSetting"
                                    :disabled="!!streamingField" @click="handlePolishSetting">
                                    AI 润色
                                </el-button>
                                <el-button type="primary" :disabled="!!streamingField" @click="handleSaveSetting">
                                    保存设定
                                </el-button>
                            </div>
                        </div>
                    </template>
                    <el-input v-model="polishInstructions.setting" class="polish-instruction"
                        :disabled="!!streamingField" placeholder="可选：本次调整要求，如“补充力量体系限制，其他内容不变”" />
                    <el-input v-model="novel.setting" type="textarea" :rows="6" :disabled="!!streamingField"
                        placeholder="描述小说的世界观背景、时代、规则、势力分布..." />
                </el-card>

                <el-card shadow="never" class="box-card">
                    <template #header>
                        <div class="card-header">
                            <span>{{ isShort ? '完整短篇大纲' : '主线总纲' }}</span>
                            <div class="header-actions">
                                <span v-if="polishingOutline" class="stream-hint">正在结合世界观与人物调整…</span>
                                <el-button type="success" :loading="polishingOutline"
                                    :disabled="!!streamingField" @click="handlePolishOutline">
                                    {{ isShort && !novel.outline.trim() ? 'AI 生成大纲' : 'AI 润色' }}
                                </el-button>
                                <el-button type="primary" :disabled="!!streamingField" @click="handleSaveOutline">
                                    {{ isShort ? '保存大纲' : '保存总纲' }}
                                </el-button>
                            </div>
                        </div>
                    </template>
                    <div v-if="isShort" class="target-words-setting">
                        <span>目标字数</span>
                        <el-input-number v-model="novel.target_words" :min="3000" :max="20000" :step="1000"
                            :disabled="!!streamingField" />
                        <span>字</span>
                        <el-button size="small" :disabled="!!streamingField" @click="handleSaveTargetWords">保存篇幅</el-button>
                        <span class="target-hint">修改篇幅不会自动覆盖已有大纲或正文</span>
                    </div>
                    <el-input v-model="polishInstructions.outline" class="polish-instruction"
                        :disabled="!!streamingField" :placeholder="isShort ? '可选：如“强化转折，保留既定结局”' : '可选：本次调整要求，如“强化第二阶段的冲突，保留现有结局”'" />
                    <el-input v-if="isShort" v-model="novel.outline" type="textarea" :rows="12"
                        :disabled="!!streamingField"
                        placeholder="包含核心冲突、人物目标、开端、发展、转折、高潮、明确结局和分段任务。可先填写创意，再点击「AI 生成大纲」。" />
                    <el-input v-else v-model="novel.outline" type="textarea" :rows="12" :disabled="!!streamingField"
                        placeholder="在这里编辑小说的主线总纲...&#10;先填好世界观设定，然后点击「AI 润色」让模型帮你扩写/打磨总纲" />
                </el-card>
            </el-tab-pane>

            <!-- 目录 -->
            <el-tab-pane v-if="!isShort" label="目录" name="toc">
                <el-card shadow="never" class="box-card">
                    <template #header>
                        <div class="card-header">
                            <span>卷与章节</span>
                            <div class="header-actions">
                                <el-button size="small" :icon="FolderOpened" @click="goVolumes">管理卷章</el-button>
                            </div>
                        </div>
                    </template>
                    <el-empty v-if="!volumes.length" description="还没有卷，去「管理卷章」创建或 AI 生成">
                        <el-button type="primary" @click="goVolumes">去创建卷</el-button>
                    </el-empty>
                    <div v-else class="toc-list">
                        <div v-for="vol in volumes" :key="vol.volume_id" class="toc-volume">
                            <div class="toc-volume-title">
                                第{{ vol.volume_number }}卷 {{ vol.title }}
                                <span class="toc-count">{{ vol.chapters.length }} 章</span>
                            </div>
                            <div v-if="vol.chapters.length" class="toc-chapters">
                                <div v-for="ch in vol.chapters" :key="ch.chapter_id" class="toc-chapter"
                                    @click="goRead(ch.chapter_id)">
                                    <span class="chapter-name">第{{ ch.chapter_number }}章 {{ ch.title }}</span>
                                    <el-tag size="small" :type="statusType(ch.status)">{{ statusText(ch.status) }}</el-tag>
                                </div>
                            </div>
                            <div v-else class="toc-empty">本卷暂无章节</div>
                        </div>
                    </div>
                </el-card>
            </el-tab-pane>
        </el-tabs>

        <ChapterSearchDialog v-if="!isShort" v-model="searchVisible" :novel-id="novelId" @select="goRead" />
    </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
    Aim, Download, FolderOpened, Plus, Reading, Search, User, VideoPlay
} from '@element-plus/icons-vue'
import { novelApi } from '@/api/novel'
import { chapterApi } from '@/api/chapter'
import { useUserSettings } from '@/stores/userSettings'
import { formatDate, coverChar } from '@/utils/format'
import ModelSelector from '@/components/ModelSelector.vue'
import NovelNav from '@/components/NovelNav.vue'
import ChapterSearchDialog from '@/components/ChapterSearchDialog.vue'

const route = useRoute()
const router = useRouter()
const novelId = route.params.novelId
const userSettings = useUserSettings()

const loading = ref(false)
const activeTab = ref('detail')
function emptyProtagonist() {
    return {
        name: '', gender: '', age: '', identity: '', appearance: '',
        personality: '', abilities: '', goal: '', background: '', notes: ''
    }
}

const novel = ref({
    title: '', setting: '', outline: '', summary: '', updated_at: '',
    writing_mode: 'long', target_words: null, content_chapter_id: null,
    genre: '', sub_genres: [], custom_tags: [],
    protagonist: emptyProtagonist(), key_characters: []
})
const genderOptions = [
    { value: 'male', label: '男' },
    { value: 'female', label: '女' },
    { value: 'unknown', label: '未知' },
    { value: 'none', label: '无性别' },
    { value: 'fluid', label: '可变' },
    { value: 'custom', label: '自定义' }
]
const genreLibrary = ref([])
const subGenreOptions = computed(() => genreLibrary.value.filter((g) => g.key !== novel.value.genre))
const volumes = ref([])
const readProgress = ref(null)
const modelSelectorRef = ref(null)
const searchVisible = ref(false)

const polishingSetting = ref(false)
const polishingOutline = ref(false)
const polishInstructions = ref({ setting: '', outline: '' })

// 同一时间只允许一个调整任务，避免不同字段的结果相互覆盖
const streamingField = ref('')

const isShort = computed(() => novel.value.writing_mode === 'short')
const canRead = computed(() => isShort.value ? !!novel.value.content_chapter_id : chapterCount.value > 0)
const chapterCount = computed(() => volumes.value.reduce((sum, v) => sum + v.chapters.length, 0))
const allChapters = computed(() => volumes.value.flatMap((v) => v.chapters))
const hasProgress = computed(() => {
    if (isShort.value) return readProgress.value?.chapter_id === novel.value.content_chapter_id
    return !!readProgress.value?.chapter_id &&
        allChapters.value.some((c) => c.chapter_id === readProgress.value.chapter_id)
})

const STATUS_TEXT = { draft: '草稿', outline: '章纲', completed: '已完成', generating: '生成中' }
const STATUS_TYPE = { draft: 'info', outline: 'warning', completed: 'success', generating: 'primary' }
const statusText = (s) => STATUS_TEXT[s] || s || '草稿'
const statusType = (s) => STATUS_TYPE[s] || 'info'

function getSelectedModel() {
    const payload = modelSelectorRef.value?.getModelPayload?.() || {}
    return {
        model: payload.model || userSettings.localModel,
        useRemote: payload.useRemote ?? userSettings.useRemote
    }
}

async function loadGenres() {
    try {
        genreLibrary.value = await novelApi.genres()
    } catch (e) {
        // 错误已由拦截器统一处理
    }
}

async function handleSaveGenre() {
    try {
        await novelApi.update(novelId, {
            genre: novel.value.genre || '',
            sub_genres: novel.value.sub_genres || [],
            custom_tags: novel.value.custom_tags || []
        })
        ElMessage.success('题材已保存，后续生成将按此约束')
    } catch (e) {
        // 错误已由拦截器统一处理
    }
}

function addKeyCharacter() {
    novel.value.key_characters.push({
        name: '', role: '', gender: '', relation: '', personality: '', notes: ''
    })
}

function removeKeyCharacter(index) {
    novel.value.key_characters.splice(index, 1)
}

async function handleSaveCast() {
    const protagonist = novel.value.protagonist || {}
    if (!protagonist.name && !novel.value.key_characters.length) {
        ElMessage.warning('主角和重要人物都为空，无需保存')
        return
    }
    try {
        await novelApi.update(novelId, {
            protagonist: protagonist,
            key_characters: novel.value.key_characters
        })
        ElMessage.success('人物设定已保存，并同步到角色卡')
    } catch (e) {
        // 错误已由拦截器统一处理
    }
}

async function loadDetail() {
    loading.value = true
    try {
        const data = await novelApi.get(novelId)
        novel.value = {
            title: data.title || '',
            setting: data.setting || '',
            outline: data.outline || '',
            summary: data.summary || '',
            updated_at: data.updated_at || '',
            writing_mode: data.writing_mode || 'long',
            target_words: data.target_words,
            content_chapter_id: data.content_chapter_id,
            genre: data.genre || '',
            sub_genres: data.sub_genres || [],
            custom_tags: data.custom_tags || [],
            protagonist: { ...emptyProtagonist(), ...(data.protagonist || {}) },
            key_characters: data.key_characters || []
        }
    } catch (e) {
        // 错误已由 request.js 拦截器统一处理
    } finally {
        loading.value = false
    }
}

async function loadToc() {
    if (isShort.value) {
        volumes.value = []
        return
    }
    try {
        volumes.value = await chapterApi.toc(novelId)
    } catch (e) {
        // 错误已由拦截器处理
    }
}

async function loadProgress() {
    try {
        readProgress.value = await chapterApi.getReadingProgress(novelId)
    } catch (e) {
        readProgress.value = null
    }
}

function cleanSummary(text, limit = 220) {
    return (text || '')
        .replace(/【小说标题】|【世界观设定】|【主线总纲】/g, ' ')
        .replace(/[#*>`~\-]/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, limit)
}

async function handleSaveSetting() {
    if (!novel.value.title) {
        ElMessage.warning('小说数据未加载，无法保存')
        return
    }
    try {
        await novelApi.update(novelId, { setting: novel.value.setting })
        novel.value.summary = cleanSummary(novel.value.setting || novel.value.outline)
        ElMessage.success('设定已保存')
    } catch (e) {
        // 错误已由拦截器处理
    }
}

async function handleSaveOutline() {
    if (!novel.value.title) {
        ElMessage.warning('小说数据未加载，无法保存')
        return
    }
    try {
        await novelApi.saveOutline(novelId, novel.value.outline)
        if (!novel.value.setting) {
            novel.value.summary = cleanSummary(novel.value.outline)
        }
        ElMessage.success(isShort.value
            ? '短篇大纲已保存，可点击「进入正文」开始生成'
            : '总纲已保存')
    } catch (e) {
        // 错误已由拦截器处理
    }
}

async function handleSaveTargetWords() {
    try {
        await novelApi.update(novelId, { target_words: novel.value.target_words })
        ElMessage.success('目标字数已保存；已有大纲和正文不会被自动覆盖')
    } catch (e) {
        // 错误已由拦截器处理
    }
}

async function runPolish(field, successMsg) {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择一个模型')
        return
    }
    const flag = field === 'setting' ? polishingSetting : polishingOutline
    flag.value = true
    streamingField.value = field
    try {
        const result = await novelApi.polish(novelId, {
            target: field,
            content: novel.value[field],
            instruction: polishInstructions.value[field],
            model,
            use_remote: useRemote
        })
        novel.value[field] = (result.content || '').trim()
        ElMessage.success(successMsg)
    } catch (e) {
        // 请求失败时保留当前草稿，错误由拦截器统一提示
    } finally {
        flag.value = false
        streamingField.value = ''
    }
}

async function handlePolishSetting() {
    if (!novel.value.setting.trim()) {
        ElMessage.warning('世界观设定为空，先写点东西吧')
        return
    }
    await runPolish('setting', '世界观调整完成，请检查后点击「保存设定」')
}

async function handlePolishOutline() {
    const hasOutline = novel.value.outline.trim().length > 10
    if (isShort.value && !hasOutline) {
        const { model, useRemote } = getSelectedModel()
        if (!model) {
            ElMessage.warning('请先选择一个模型')
            return
        }
        polishingOutline.value = true
        streamingField.value = 'outline'
        try {
            const result = await novelApi.generateOutline(novelId, model, useRemote)
            novel.value.outline = (result.main_plot || '').trim()
            ElMessage.success('短篇大纲生成完成，请人工检查后保存')
        } catch (e) {
            // 错误已由拦截器处理
        } finally {
            polishingOutline.value = false
            streamingField.value = ''
        }
        return
    }
    await runPolish(
        'outline',
        isShort.value
            ? '短篇大纲调整完成，请检查后保存'
            : hasOutline ? '总纲调整完成，请检查后保存' : '总纲生成完成，请调整后保存'
    )
}

function startReading() {
    if (isShort.value) {
        if (novel.value.content_chapter_id) goRead(novel.value.content_chapter_id)
        return
    }
    const progressChapter = hasProgress.value ? readProgress.value.chapter_id : null
    const target = progressChapter || allChapters.value[0]?.chapter_id
    if (target) goRead(target)
}

function goRead(chapterId) {
    router.push(`/novels/${novelId}/chapters/${chapterId}`)
}

function goContent() {
    if (novel.value.content_chapter_id) {
        router.push(`/novels/${novelId}/chapters/${novel.value.content_chapter_id}/edit`)
    }
}

function goVolumes() {
    router.push(`/novels/${novelId}/volumes`)
}

async function handleDownload() {
    try {
        await novelApi.download(novelId)
    } catch (e) {
        // 错误已由拦截器处理
    }
}

onMounted(async () => {
    await loadDetail()
    await Promise.all([loadToc(), loadProgress(), loadGenres()])
})
</script>

<style scoped>
.novel-detail-page {
    padding: 24px;
    min-height: calc(100vh - 56px);
}

.hero-card {
    margin-bottom: 16px;
    border-radius: 10px;
}

.hero {
    display: flex;
    gap: 24px;
}

.cover {
    width: 120px;
    height: 160px;
    flex-shrink: 0;
    border-radius: 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    background: linear-gradient(135deg, #409eff 0%, #6a5acd 100%);
}

.cover-char {
    font-size: 56px;
    font-weight: 700;
    color: #fff;
    opacity: 0.9;
}

.hero-main {
    flex: 1;
    min-width: 0;
}

.hero-main h1 {
    margin: 0 0 10px;
    font-size: 26px;
    line-height: 1.35;
    color: #303133;
    word-break: break-all;
}

.hero-summary {
    margin: 0 0 12px;
    font-size: 14px;
    line-height: 1.8;
    color: #606266;
    max-height: 76px;
    overflow: hidden;
    display: -webkit-box;
    -webkit-line-clamp: 3;
    -webkit-box-orient: vertical;
}

.hero-meta {
    display: flex;
    align-items: center;
    gap: 14px;
    font-size: 12px;
    color: #909399;
    margin-bottom: 16px;
}

.hero-actions {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
}

.detail-tabs {
    background: #fff;
    padding: 8px 20px 20px;
    border-radius: 10px;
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

.header-actions {
    display: flex;
    gap: 10px;
    align-items: center;
    flex-wrap: wrap;
    font-weight: normal;
}

.target-words-setting {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    margin-bottom: 12px;
    color: #606266;
    font-size: 14px;
}

.target-hint {
    color: #909399;
    font-size: 12px;
}

.polish-instruction {
    margin-bottom: 8px;
}

.stream-hint {
    font-size: 12px;
    font-weight: normal;
    color: #909399;
}

.genre-hint {
    font-size: 12px;
    color: #909399;
    line-height: 1.6;
}

.cast-divider {
    margin: 4px 0 10px;
    font-size: 13px;
    font-weight: 600;
    color: #606266;
}

.key-char-row {
    display: flex;
    gap: 8px;
    margin-bottom: 8px;
    flex-wrap: wrap;
}

.toc-list {
    display: flex;
    flex-direction: column;
    gap: 18px;
}

.toc-volume-title {
    font-size: 15px;
    font-weight: 600;
    color: #303133;
    padding-bottom: 8px;
    border-bottom: 1px solid #f2f3f5;
    margin-bottom: 8px;
}

.toc-count {
    margin-left: 10px;
    font-size: 12px;
    font-weight: normal;
    color: #909399;
}

.toc-chapters {
    display: flex;
    flex-direction: column;
}

.toc-chapter {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 9px 10px;
    border-radius: 6px;
    cursor: pointer;
    transition: background-color 0.15s;
}

.toc-chapter:hover {
    background-color: #f5f7fa;
}

.chapter-name {
    font-size: 14px;
    color: #303133;
}

.toc-empty {
    padding: 8px 10px;
    font-size: 13px;
    color: #b1b3b8;
}
</style>
