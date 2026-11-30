<template>
    <el-dialog v-model="visible" title="全书搜索" width="680px" :close-on-click-modal="false" @opened="focusInput">
        <el-input ref="inputRef" v-model="keyword" size="large" clearable :prefix-icon="Search"
            placeholder="搜索章节标题、章纲或正文内容" @input="handleInput" @keyup.enter="doSearch" />
        <div class="result-area" v-loading="loading">
            <div v-if="!keyword.trim()" class="tip">输入关键字后自动搜索，支持正文内容检索。</div>
            <div v-else-if="!loading && !results.length" class="tip">没有找到「{{ keyword }}」相关内容。</div>
            <div v-for="item in results" :key="item.chapter_id" class="result-item" @click="selectChapter(item)">
                <div class="result-head">
                    <span class="result-title">第{{ item.chapter_number }}章 {{ item.title }}</span>
                    <el-tag size="small" :type="statusType(item.status)">{{ statusText(item.status) }}</el-tag>
                </div>
                <div class="result-meta">
                    <span>{{ item.volume_title }}</span>
                    <span>命中：{{ matchText(item.matched_in) }}</span>
                </div>
                <div class="result-snippet">
                    <template v-for="(part, idx) in splitSnippet(item.snippet)" :key="idx">
                        <mark v-if="part.hit">{{ part.text }}</mark>
                        <span v-else>{{ part.text }}</span>
                    </template>
                </div>
            </div>
        </div>
    </el-dialog>
</template>

<script setup>
import { ref, computed, watch, onBeforeUnmount } from 'vue'
import { Search } from '@element-plus/icons-vue'
import { chapterApi } from '@/api/chapter'

const props = defineProps({
    modelValue: { type: Boolean, default: false },
    novelId: { type: [String, Number], required: true }
})
const emit = defineEmits(['update:modelValue', 'select'])

const visible = computed({
    get: () => props.modelValue,
    set: (val) => emit('update:modelValue', val)
})

const inputRef = ref(null)
const keyword = ref('')
const results = ref([])
const loading = ref(false)
let timer = 0
let seq = 0

const STATUS_TEXT = { draft: '草稿', outline: '章纲', completed: '已完成', generating: '生成中' }
const STATUS_TYPE = { draft: 'info', outline: 'warning', completed: 'success', generating: 'primary' }
const statusText = (s) => STATUS_TEXT[s] || s || '草稿'
const statusType = (s) => STATUS_TYPE[s] || 'info'
const matchText = (m) => ({ content: '正文', outline: '章纲', title: '标题' }[m] || '内容')

function focusInput() {
    setTimeout(() => inputRef.value?.focus(), 50)
}

function handleInput() {
    if (timer) clearTimeout(timer)
    timer = setTimeout(doSearch, 350)
}

async function doSearch() {
    if (timer) {
        clearTimeout(timer)
        timer = 0
    }
    const kw = keyword.value.trim()
    if (!kw) {
        results.value = []
        return
    }
    const current = ++seq
    loading.value = true
    try {
        const data = await chapterApi.search(props.novelId, kw, 30)
        // 只接受最后一次请求的结果，避免快速输入时旧结果覆盖新结果
        if (current === seq) results.value = data || []
    } catch (e) {
        if (current === seq) results.value = []
    } finally {
        if (current === seq) loading.value = false
    }
}

function splitSnippet(snippet) {
    const kw = keyword.value.trim()
    const text = snippet || ''
    if (!kw) return [{ text, hit: false }]
    const parts = []
    let start = 0
    let pos = text.indexOf(kw)
    while (pos >= 0) {
        if (pos > start) parts.push({ text: text.slice(start, pos), hit: false })
        parts.push({ text: kw, hit: true })
        start = pos + kw.length
        pos = text.indexOf(kw, start)
    }
    if (start < text.length) parts.push({ text: text.slice(start), hit: false })
    return parts
}

function selectChapter(item) {
    visible.value = false
    emit('select', item.chapter_id)
}

watch(visible, (val) => {
    if (!val) {
        if (timer) clearTimeout(timer)
        timer = 0
    }
})

onBeforeUnmount(() => {
    if (timer) clearTimeout(timer)
})
</script>

<style scoped>
.result-area {
    margin-top: 14px;
    min-height: 160px;
    max-height: 460px;
    overflow-y: auto;
}

.tip {
    padding: 30px 0;
    text-align: center;
    font-size: 13px;
    color: #909399;
}

.result-item {
    padding: 12px 14px;
    border-radius: 8px;
    cursor: pointer;
    transition: background-color 0.15s;
    border-bottom: 1px solid #f2f3f5;
}

.result-item:hover {
    background-color: #f5f7fa;
}

.result-head {
    display: flex;
    align-items: center;
    gap: 10px;
}

.result-title {
    font-size: 14px;
    font-weight: 600;
    color: #303133;
}

.result-meta {
    display: flex;
    gap: 14px;
    margin: 6px 0;
    font-size: 12px;
    color: #909399;
}

.result-snippet {
    font-size: 13px;
    line-height: 1.7;
    color: #606266;
    word-break: break-all;
}

.result-snippet mark {
    background-color: #fff3c4;
    color: #d48806;
    padding: 0 2px;
}
</style>
