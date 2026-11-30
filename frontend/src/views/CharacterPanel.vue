<template>
    <div class="character-page" v-loading="loading">
        <NovelNav :novel-id="novelId" active="characters" :writing-mode="novel?.writing_mode" />
        <div class="page-header">
            <el-button :icon="ArrowLeft" @click="goBack">返回小说</el-button>
            <h1>{{ isShort ? '角色设定' : '角色管理' }}</h1>
            <div class="header-actions">
                <ModelSelector ref="modelSelectorRef" />
                <el-button v-if="!isShort" :loading="checking" @click="handleCheckConsistency">一致性检查</el-button>
                <el-button v-if="!isShort" :loading="loadingSnapshot" @click="openSnapshot">世界状态快照</el-button>
                <el-button v-if="!isShort" type="primary" :loading="extracting" @click="openExtract">从章节提取角色</el-button>
                <el-button :icon="Refresh" @click="loadAll">刷新</el-button>
            </div>
        </div>

        <el-card shadow="never" class="box-card">
            <template #header>
                <div class="card-header">
                    <span>角色列表（{{ total }}）</span>
                    <div class="header-filters">
                        <el-select v-model="entityFilter" placeholder="全部类型" clearable size="small"
                            style="width: 130px" @change="handleFilterChange">
                            <el-option v-for="opt in entityOptions" :key="opt.value" :label="opt.label"
                                :value="opt.value" />
                        </el-select>
                        <el-input v-model="keyword" placeholder="搜索姓名 / 别名" clearable style="width: 220px" />
                    </div>
                </div>
            </template>
            <el-table :data="characters" style="width: 100%" @row-click="openEdit">
                <el-table-column prop="name" label="姓名" width="140">
                    <template #default="{ row }">
                        <span class="name-cell">{{ row.name }}</span>
                        <el-tag v-if="!row.is_alive" size="small" type="info" class="dead-tag">已死亡</el-tag>
                    </template>
                </el-table-column>
                <el-table-column prop="alias" label="别名" width="140" show-overflow-tooltip />
                <el-table-column label="类型" width="90" align="center">
                    <template #default="{ row }">
                        <el-tag size="small" :type="entityTagType(row.entity_type)">
                            {{ row.entity_type_label || '人物' }}
                        </el-tag>
                    </template>
                </el-table-column>
                <el-table-column label="性别" width="90" align="center">
                    <template #default="{ row }">
                        <el-tooltip v-if="row.gender_notes" :content="row.gender_notes" placement="top">
                            <span class="gender-with-note">{{ row.gender_label || '未知' }}</span>
                        </el-tooltip>
                        <span v-else>{{ row.gender_label || '未知' }}</span>
                    </template>
                </el-table-column>
                <el-table-column prop="age" label="年龄" width="80" align="center" />
                <el-table-column label="重要度" width="100" align="center">
                    <template #default="{ row }">
                        <el-tag size="small" :type="importanceType(row.importance)">{{ row.importance }}</el-tag>
                    </template>
                </el-table-column>
                <el-table-column prop="current_status" label="当前状态" min-width="200" show-overflow-tooltip />
                <el-table-column prop="last_appearance_chapter" label="最近出场章" width="110" align="center" />
                <el-table-column label="操作" width="150" fixed="right">
                    <template #default="{ row }">
                        <el-button size="small" type="primary" plain @click.stop="openEdit(row)">编辑</el-button>
                        <el-button size="small" type="danger" plain @click.stop="handleDelete(row)">删除</el-button>
                    </template>
                </el-table-column>
                <template #empty>
                    <el-empty description="暂无角色。可在章节生成后手动提取角色。" :image-size="60" />
                </template>
            </el-table>
            <div class="pager">
                <el-pagination background layout="total, prev, pager, next, sizes" :total="total"
                    :page-size="pageSize" :current-page="page" :page-sizes="[20, 50, 100]"
                    @current-change="handlePageChange" @size-change="handleSizeChange" />
            </div>
        </el-card>

        <!-- 物品 / 器灵（仅长篇） -->
        <el-card v-if="!isShort" shadow="never" class="box-card item-card">
            <template #header>
                <div class="card-header">
                    <span>物品 / 器灵（{{ items.length }}）</span>
                    <div class="header-filters">
                        <el-select v-model="itemSpiritFilter" placeholder="全部物品" clearable size="small"
                            style="width: 130px" @change="loadItems">
                            <el-option label="仅有器灵" value="true" />
                            <el-option label="仅普通物品" value="false" />
                        </el-select>
                        <el-input v-model="itemKeyword" placeholder="搜索物品 / 器灵名" clearable size="small"
                            style="width: 200px" />
                        <el-button type="primary" size="small" :icon="Plus" @click="openItemCreate">新增物品</el-button>
                    </div>
                </div>
            </template>
            <el-table :data="items" style="width: 100%" @row-click="openItemEdit">
                <el-table-column prop="name" label="名称" width="150">
                    <template #default="{ row }">
                        <span class="name-cell">{{ row.name }}</span>
                        <el-tag v-if="row.is_lost" size="small" type="info">已遗失</el-tag>
                    </template>
                </el-table-column>
                <el-table-column label="类型" width="90" align="center">
                    <template #default="{ row }">
                        <el-tag size="small" :type="itemTagType(row.item_type)">
                            {{ row.item_type_label || '其他' }}
                        </el-tag>
                    </template>
                </el-table-column>
                <el-table-column label="器灵" width="140">
                    <template #default="{ row }">
                        <el-tag v-if="row.has_spirit" size="small" type="warning">器灵</el-tag>
                        <span v-if="row.has_spirit && row.spirit_name" class="spirit-name">{{ row.spirit_name }}</span>
                        <span v-else-if="!row.has_spirit" class="muted">无</span>
                    </template>
                </el-table-column>
                <el-table-column label="器灵性别" width="100" align="center">
                    <template #default="{ row }">
                        <span>{{ row.spirit_gender_label || '—' }}</span>
                    </template>
                </el-table-column>
                <el-table-column prop="owner_name" label="持有者" width="120">
                    <template #default="{ row }">
                        <span>{{ row.owner_name || '无主' }}</span>
                    </template>
                </el-table-column>
                <el-table-column prop="description" label="描述" min-width="200" show-overflow-tooltip />
                <el-table-column label="操作" width="150" fixed="right">
                    <template #default="{ row }">
                        <el-button size="small" type="primary" plain @click.stop="openItemEdit(row)">编辑</el-button>
                        <el-button size="small" type="danger" plain @click.stop="handleItemDelete(row)">删除</el-button>
                    </template>
                </el-table-column>
                <template #empty>
                    <el-empty description="暂无物品。可手动新增刀剑、法宝、系统、器灵等。" :image-size="60" />
                </template>
            </el-table>
        </el-card>

        <!-- 编辑角色卡 -->
        <el-dialog v-model="editDialog" title="角色卡" width="720px" :close-on-click-modal="false">
            <el-form :model="editForm" label-width="96px">
                <el-row :gutter="16">
                    <el-col :span="12">
                        <el-form-item label="姓名">
                            <el-input v-model="editForm.name" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item label="别名">
                            <el-input v-model="editForm.alias" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="8">
                        <el-form-item label="实体类型">
                            <el-select v-model="editForm.entity_type" style="width: 100%">
                                <el-option v-for="opt in entityOptions" :key="opt.value" :label="opt.label"
                                    :value="opt.value" />
                            </el-select>
                        </el-form-item>
                    </el-col>
                    <el-col :span="8">
                        <el-form-item label="性别">
                            <el-select v-model="editForm.gender" style="width: 100%">
                                <el-option v-for="opt in genderOptions" :key="opt.value" :label="opt.label"
                                    :value="opt.value" />
                            </el-select>
                        </el-form-item>
                    </el-col>
                    <el-col :span="8">
                        <el-form-item label="年龄">
                            <el-input-number v-model="editForm.age" :min="0" :max="9999" style="width: 100%" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="8">
                        <el-form-item label="重要度">
                            <el-input-number v-model="editForm.importance" :min="1" :max="10" style="width: 100%" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item label="是否存活">
                            <el-switch v-model="editForm.is_alive" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="6">
                        <el-form-item label="首次出场">
                            <el-input-number v-model="editForm.first_appearance_chapter" :min="0" :controls="false"
                                style="width: 100%" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="6">
                        <el-form-item label="最近出场">
                            <el-input-number v-model="editForm.last_appearance_chapter" :min="0" :controls="false"
                                style="width: 100%" />
                        </el-form-item>
                    </el-col>
                </el-row>
                <el-form-item label="外貌">
                    <el-input v-model="editForm.appearance" type="textarea" :rows="2" />
                </el-form-item>
                <el-form-item label="性格">
                    <el-input v-model="editForm.personality" type="textarea" :rows="2" />
                </el-form-item>
                <el-form-item label="背景">
                    <el-input v-model="editForm.background" type="textarea" :rows="2" />
                </el-form-item>
                <el-form-item label="能力">
                    <el-input v-model="editForm.abilities" type="textarea" :rows="2" />
                </el-form-item>
                <el-form-item label="性别说明">
                    <el-input v-model="editForm.gender_notes" type="textarea" :rows="2"
                        placeholder="如：器灵可化形为女性；系统无性别；性别随宿主变化" />
                </el-form-item>
                <el-form-item label="当前状态">
                    <el-input v-model="editForm.current_status" type="textarea" :rows="2" />
                </el-form-item>
                <el-form-item label="备注">
                    <el-input v-model="editForm.notes" type="textarea" :rows="2" />
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="editDialog = false">取消</el-button>
                <el-button type="primary" :loading="saving" @click="handleSave">保存</el-button>
            </template>
        </el-dialog>

        <!-- 编辑物品 / 器灵 -->
        <el-dialog v-model="itemDialog" :title="editingItemId ? '物品 / 器灵' : '新增物品 / 器灵'" width="660px"
            :close-on-click-modal="false">
            <el-form :model="itemForm" label-width="96px">
                <el-row :gutter="16">
                    <el-col :span="12">
                        <el-form-item label="名称" required>
                            <el-input v-model="itemForm.name" placeholder="如：归墟剑、系统面板" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item label="类型">
                            <el-select v-model="itemForm.item_type" style="width: 100%">
                                <el-option v-for="opt in itemTypeOptions" :key="opt.value" :label="opt.label"
                                    :value="opt.value" />
                            </el-select>
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item label="持有者">
                            <el-select v-model="itemForm.owner_id" clearable filterable placeholder="无主"
                                style="width: 100%">
                                <el-option v-for="c in ownerOptions" :key="c.id" :label="c.name" :value="c.id" />
                            </el-select>
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item label="是否遗失">
                            <el-switch v-model="itemForm.is_lost" />
                        </el-form-item>
                    </el-col>
                </el-row>
                <el-form-item label="描述">
                    <el-input v-model="itemForm.description" type="textarea" :rows="2" />
                </el-form-item>
                <el-form-item label="有器灵">
                    <el-switch v-model="itemForm.has_spirit" />
                    <span class="form-hint">无灵智的刀剑、丹药、系统可关闭</span>
                </el-form-item>
                <template v-if="itemForm.has_spirit">
                    <el-row :gutter="16">
                        <el-col :span="12">
                            <el-form-item label="器灵名称">
                                <el-input v-model="itemForm.spirit_name" placeholder="如：剑灵小归" />
                            </el-form-item>
                        </el-col>
                        <el-col :span="12">
                            <el-form-item label="器灵性别">
                                <el-select v-model="itemForm.spirit_gender" clearable placeholder="可不填"
                                    style="width: 100%">
                                    <el-option v-for="opt in genderOptions" :key="opt.value" :label="opt.label"
                                        :value="opt.value" />
                                </el-select>
                            </el-form-item>
                        </el-col>
                    </el-row>
                    <el-form-item label="器灵性格">
                        <el-input v-model="itemForm.spirit_personality" type="textarea" :rows="2" />
                    </el-form-item>
                    <el-form-item label="器灵说明">
                        <el-input v-model="itemForm.spirit_notes" type="textarea" :rows="2"
                            placeholder="如：器灵可化形为少女；性别随宿主变化" />
                    </el-form-item>
                </template>
                <el-form-item label="备注">
                    <el-input v-model="itemForm.notes" type="textarea" :rows="2" />
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="itemDialog = false">取消</el-button>
                <el-button type="primary" :loading="itemSaving" @click="handleItemSave">保存</el-button>
            </template>
        </el-dialog>

        <!-- 世界状态快照 -->
        <el-dialog v-model="snapshotDialog" title="当前世界状态快照" width="720px">
            <div class="pre-wrap">{{ snapshotText || '暂无快照数据' }}</div>
        </el-dialog>

        <!-- 一致性检查 -->
        <el-dialog v-model="issuesDialog" title="角色一致性检查" width="760px">
            <el-table :data="issues" max-height="460">
                <el-table-column label="严重度" width="90">
                    <template #default="{ row }">
                        <el-tag size="small" :type="severityType(row.severity)">{{ row.severity }}</el-tag>
                    </template>
                </el-table-column>
                <el-table-column prop="category" label="类别" width="90" />
                <el-table-column prop="description" label="问题" min-width="240" />
                <el-table-column prop="suggestion" label="建议" min-width="200" />
                <template #empty><el-empty description="未发现一致性问题" :image-size="60" /></template>
            </el-table>
        </el-dialog>

        <!-- 从章节提取角色 -->
        <el-dialog v-model="extractDialog" title="从章节提取角色" width="520px" :close-on-click-modal="false">
            <el-form label-width="90px">
                <el-form-item label="章节">
                    <el-select v-model="extractChapterId" filterable placeholder="选择章节" style="width: 100%">
                        <el-option-group v-for="vol in toc" :key="vol.volume_id"
                            :label="`第${vol.volume_number}卷 ${vol.title}`">
                            <el-option v-for="ch in vol.chapters" :key="ch.chapter_id"
                                :label="`第${ch.chapter_number}章 ${ch.title}`" :value="ch.chapter_id" />
                        </el-option-group>
                    </el-select>
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="extractDialog = false">取消</el-button>
                <el-button type="primary" :loading="extracting" @click="handleExtract">开始提取</el-button>
            </template>
        </el-dialog>
    </div>
</template>

<script setup>
import { ref, computed, onMounted, watch, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, Refresh, Plus } from '@element-plus/icons-vue'
import { characterApi } from '@/api/character'
import { chapterApi } from '@/api/chapter'
import { novelApi } from '@/api/novel'
import { useUserSettings } from '@/stores/userSettings'
import ModelSelector from '@/components/ModelSelector.vue'
import NovelNav from '@/components/NovelNav.vue'

const route = useRoute()
const router = useRouter()
const novelId = route.params.novelId
const userSettings = useUserSettings()
const modelSelectorRef = ref(null)

const novel = ref(null)
const isShort = computed(() => (novel.value?.writing_mode || 'long') === 'short')

const loading = ref(false)
const characters = ref([])
const keyword = ref('')
const entityFilter = ref('')
const entityOptions = [
    { value: 'human', label: '人物' },
    { value: 'beast', label: '妖兽' },
    { value: 'spirit', label: '器灵' },
    { value: 'item', label: '物品' },
    { value: 'system', label: '系统' },
    { value: 'organization', label: '组织' },
    { value: 'other', label: '其他' }
]
const genderOptions = [
    { value: 'male', label: '男' },
    { value: 'female', label: '女' },
    { value: 'unknown', label: '未知' },
    { value: 'none', label: '无性别' },
    { value: 'fluid', label: '可变' },
    { value: 'custom', label: '自定义' }
]
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
let searchTimer = 0

const editDialog = ref(false)
const saving = ref(false)
const editingId = ref(null)
const editForm = ref({})

// 物品 / 器灵
const items = ref([])
const itemKeyword = ref('')
const itemSpiritFilter = ref('')
const itemDialog = ref(false)
const itemSaving = ref(false)
const editingItemId = ref(null)
const itemForm = ref({})
const ownerOptions = ref([])
const itemTypeOptions = [
    { value: 'weapon', label: '武器' },
    { value: 'artifact', label: '法宝' },
    { value: 'pill', label: '丹药' },
    { value: 'system', label: '系统' },
    { value: 'other', label: '其他' }
]
let itemSearchTimer = 0

function itemTagType(type) {
    return {
        weapon: 'danger',
        artifact: 'warning',
        pill: 'success',
        system: 'primary',
        other: 'info'
    }[type] || 'info'
}

function emptyItemForm() {
    return {
        name: '',
        item_type: 'weapon',
        owner_id: null,
        is_lost: false,
        description: '',
        has_spirit: false,
        spirit_name: '',
        spirit_gender: '',
        spirit_personality: '',
        spirit_notes: '',
        notes: ''
    }
}

async function loadItems() {
    try {
        items.value = await characterApi.listItems(novelId, {
            keyword: itemKeyword.value.trim(),
            has_spirit: itemSpiritFilter.value || undefined
        })
    } catch (e) {
        // 拦截器已提示
    }
}

async function loadOwnerOptions() {
    try {
        const data = await characterApi.list(novelId, { page: 1, per_page: 200 })
        ownerOptions.value = data.items || []
    } catch (e) {
        // 拦截器已提示
    }
}

watch(itemKeyword, () => {
    if (itemSearchTimer) clearTimeout(itemSearchTimer)
    itemSearchTimer = setTimeout(() => {
        itemSearchTimer = 0
        loadItems()
    }, 350)
})

function openItemCreate() {
    editingItemId.value = null
    itemForm.value = emptyItemForm()
    itemDialog.value = true
}

function openItemEdit(row) {
    editingItemId.value = row.id
    itemForm.value = {
        name: row.name || '',
        item_type: row.item_type || 'other',
        owner_id: row.owner_id || null,
        is_lost: !!row.is_lost,
        description: row.description || '',
        has_spirit: !!row.has_spirit,
        spirit_name: row.spirit_name || '',
        spirit_gender: row.spirit_gender || '',
        spirit_personality: row.spirit_personality || '',
        spirit_notes: row.spirit_notes || '',
        notes: row.notes || ''
    }
    itemDialog.value = true
}

async function handleItemSave() {
    if (!itemForm.value.name.trim()) {
        ElMessage.warning('物品名称不能为空')
        return
    }
    itemSaving.value = true
    try {
        const payload = { ...itemForm.value, owner_id: itemForm.value.owner_id || null }
        if (editingItemId.value) {
            await characterApi.updateItem(editingItemId.value, payload)
        } else {
            await characterApi.createItem(novelId, payload)
        }
        ElMessage.success('物品已保存')
        itemDialog.value = false
        await loadItems()
    } catch (e) {
        // 拦截器已提示
    } finally {
        itemSaving.value = false
    }
}

async function handleItemDelete(row) {
    try {
        await ElMessageBox.confirm(`确定删除「${row.name}」？`, '删除物品', {
            type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消'
        })
    } catch (e) {
        return
    }
    try {
        await characterApi.removeItem(row.id)
        ElMessage.success('已删除')
        await loadItems()
    } catch (e) {
        // 拦截器已提示
    }
}

const snapshotDialog = ref(false)
const loadingSnapshot = ref(false)
const snapshotText = ref('')

const issuesDialog = ref(false)
const checking = ref(false)
const issues = ref([])

const extractDialog = ref(false)
const extracting = ref(false)
const toc = ref([])
const extractChapterId = ref(null)

function entityTagType(type) {
    return {
        human: 'primary',
        beast: 'success',
        spirit: 'warning',
        item: 'info',
        system: 'danger',
        organization: 'info',
        other: 'info'
    }[type] || 'info'
}

function handleFilterChange() {
    page.value = 1
    loadCharacters()
}

function importanceType(value) {
    const n = Number(value) || 0
    if (n >= 8) return 'danger'
    if (n >= 5) return 'warning'
    return 'info'
}

function severityType(severity) {
    if (severity === 'high') return 'danger'
    if (severity === 'medium') return 'warning'
    return 'info'
}

function getSelectedModel() {
    const payload = modelSelectorRef.value?.getModelPayload?.() || {}
    return {
        model: payload.model || userSettings.localModel,
        useRemote: payload.useRemote ?? userSettings.useRemote
    }
}

async function loadCharacters() {
    loading.value = true
    try {
        const data = await characterApi.list(novelId, {
            page: page.value,
            per_page: pageSize.value,
            keyword: keyword.value.trim(),
            entity_type: entityFilter.value || undefined
        })
        characters.value = data.items || []
        total.value = data.total || 0
        if (data.page && data.page !== page.value) page.value = data.page
    } catch (e) {
        // 拦截器已提示
    } finally {
        loading.value = false
    }
}

// 角色搜索走服务端，输入防抖
watch(keyword, () => {
    if (searchTimer) clearTimeout(searchTimer)
    searchTimer = setTimeout(() => {
        searchTimer = 0
        page.value = 1
        loadCharacters()
    }, 350)
})

function handlePageChange(value) {
    page.value = value
    loadCharacters()
}

function handleSizeChange(value) {
    pageSize.value = value
    page.value = 1
    loadCharacters()
}

onBeforeUnmount(() => {
    if (searchTimer) clearTimeout(searchTimer)
    if (itemSearchTimer) clearTimeout(itemSearchTimer)
})

async function handleDelete(row) {
    try {
        await ElMessageBox.confirm(
            `确定删除角色「${row.name}」？其状态快照和关系记录会一并清理。`,
            '删除角色',
            { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
        )
    } catch (e) {
        return
    }
    try {
        await characterApi.remove(row.id)
        ElMessage.success('角色已删除')
        if (characters.value.length === 1 && page.value > 1) page.value -= 1
        await loadCharacters()
    } catch (e) {
        // 拦截器已提示
    }
}

async function loadToc() {
    try {
        toc.value = await chapterApi.toc(novelId)
    } catch (e) {
        // 拦截器已提示
    }
}

async function loadAll() {
    try {
        novel.value = await novelApi.get(novelId)
    } catch (e) {
        // 拦截器已提示
    }
    const tasks = [loadCharacters()]
    if (!isShort.value) {
        tasks.push(loadToc(), loadItems(), loadOwnerOptions())
    }
    await Promise.all(tasks)
}

function openEdit(row) {
    editingId.value = row.id
    editForm.value = {
        name: row.name || '',
        alias: row.alias || '',
        entity_type: row.entity_type || 'human',
        gender: row.gender || 'unknown',
        gender_notes: row.gender_notes || '',
        age: row.age || 0,
        appearance: row.appearance || '',
        personality: row.personality || '',
        background: row.background || '',
        abilities: row.abilities || '',
        current_status: row.current_status || '',
        importance: row.importance ?? 5,
        is_alive: row.is_alive !== false,
        first_appearance_chapter: row.first_appearance_chapter || 0,
        last_appearance_chapter: row.last_appearance_chapter || 0,
        notes: row.notes || ''
    }
    editDialog.value = true
}

async function handleSave() {
    if (!editingId.value) return
    if (!editForm.value.name.trim()) {
        ElMessage.warning('姓名不能为空')
        return
    }
    saving.value = true
    try {
        await characterApi.update(editingId.value, editForm.value)
        ElMessage.success('角色卡已保存')
        editDialog.value = false
        await loadCharacters()
    } catch (e) {
        // 拦截器已提示
    } finally {
        saving.value = false
    }
}

async function openSnapshot() {
    snapshotDialog.value = true
    if (snapshotText.value) return
    loadingSnapshot.value = true
    try {
        const data = await characterApi.worldSnapshot(novelId)
        snapshotText.value = data?.snapshot || ''
    } catch (e) {
        // 拦截器已提示
    } finally {
        loadingSnapshot.value = false
    }
}

async function handleCheckConsistency() {
    const { model } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    checking.value = true
    try {
        issues.value = await characterApi.checkConsistency(novelId, model)
        issuesDialog.value = true
    } catch (e) {
        // 拦截器已提示
    } finally {
        checking.value = false
    }
}

async function openExtract() {
    if (!toc.value.length) await loadToc()
    extractChapterId.value = null
    extractDialog.value = true
}

async function handleExtract() {
    const { model, useRemote } = getSelectedModel()
    if (!model) {
        ElMessage.warning('请先选择模型')
        return
    }
    if (!extractChapterId.value) {
        ElMessage.warning('请选择章节')
        return
    }
    extracting.value = true
    try {
        await characterApi.extract(novelId, extractChapterId.value, model, useRemote)
        ElMessage.success('角色提取完成')
        extractDialog.value = false
        await loadCharacters()
    } catch (e) {
        // 拦截器已提示
    } finally {
        extracting.value = false
    }
}

function goBack() {
    router.push(`/novels/${novelId}`)
}

onMounted(loadAll)
</script>

<style scoped>
.character-page {
    padding: 24px;
    background-color: #f0f2f5;
    min-height: calc(100vh - 56px);
}

.page-header {
    display: flex;
    align-items: center;
    gap: 16px;
    margin-bottom: 20px;
    flex-wrap: wrap;
}

.page-header h1 {
    margin: 0;
    font-size: 22px;
    flex: 1;
}

.header-actions {
    display: flex;
    gap: 10px;
    align-items: center;
    flex-wrap: wrap;
}

.box-card {
    background: #fff;
}

.card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-weight: bold;
}

.header-filters {
    display: flex;
    align-items: center;
    gap: 8px;
}

.item-card {
    margin-top: 20px;
    background: #fff;
}

.spirit-name {
    margin-left: 6px;
    color: #606266;
}

.muted {
    color: #c0c4cc;
}

.form-hint {
    margin-left: 10px;
    font-size: 12px;
    color: #909399;
}

.gender-with-note {
    border-bottom: 1px dashed #c0c4cc;
    cursor: help;
}

.name-cell {
    margin-right: 6px;
}

.dead-tag {
    margin-left: 4px;
}

.pre-wrap {
    white-space: pre-wrap;
    line-height: 1.8;
    color: #606266;
    max-height: 60vh;
    overflow: auto;
}

.pager {
    display: flex;
    justify-content: flex-end;
    margin-top: 14px;
}
</style>