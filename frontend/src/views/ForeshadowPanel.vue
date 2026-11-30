<template>
    <div class="foreshadow-page" v-loading="loading">
        <NovelNav :novel-id="novelId" active="foreshadows" />
        <div class="page-header">
            <el-button :icon="ArrowLeft" @click="goBack">返回小说</el-button>
            <h1>伏笔管理</h1>
            <div class="header-actions">
                <el-button :icon="Refresh" :loading="loading" @click="loadAll">刷新</el-button>
            </div>
        </div>

        <!-- 统计 -->
        <div class="stats-row">
            <el-card shadow="never" class="stat-card">
                <div class="stat-value">{{ stats.total }}</div>
                <div class="stat-label">伏笔总数</div>
            </el-card>
            <el-card shadow="never" class="stat-card">
                <div class="stat-value warning">{{ stats.by_status.pending || 0 }}</div>
                <div class="stat-label">待回收</div>
            </el-card>
            <el-card shadow="never" class="stat-card">
                <div class="stat-value success">{{ stats.by_status.filled || 0 }}</div>
                <div class="stat-label">已回收</div>
            </el-card>
            <el-card shadow="never" class="stat-card">
                <div class="stat-value info">{{ stats.by_status.abandoned || 0 }}</div>
                <div class="stat-label">已放弃</div>
            </el-card>
            <el-card shadow="never" class="stat-card">
                <div class="stat-value">{{ stats.unfilled_rate }}%</div>
                <div class="stat-label">未回收率</div>
            </el-card>
            <el-card shadow="never" class="stat-card">
                <div class="stat-value danger">{{ stats.critical_unfilled }}</div>
                <div class="stat-label">核心未回收</div>
            </el-card>
        </div>

        <!-- 回收提醒 -->
        <el-card v-if="reminders.length" shadow="never" class="box-card">
            <template #header>
                <div class="card-header">
                    <span>回收提醒</span>
                    <span class="sub-hint">按紧急度排序，越靠前越该尽快回收</span>
                </div>
            </template>
            <el-table :data="reminders" size="small">
                <el-table-column prop="description" label="伏笔" min-width="260" />
                <el-table-column label="重要度" width="100">
                    <template #default="{ row }">
                        <el-tag size="small" :type="importanceType(row.importance)">
                            {{ importanceText(row.importance) }}
                        </el-tag>
                    </template>
                </el-table-column>
                <el-table-column prop="buried_chapter" label="埋设章" width="90" align="center" />
                <el-table-column prop="distance" label="已跨越章数" width="110" align="center" />
                <el-table-column prop="urgency_score" label="紧急度" width="90" align="center" />
                <el-table-column label="操作" width="120">
                    <template #default="{ row }">
                        <el-button size="small" type="primary" plain @click="openResolve(row)">标记回收</el-button>
                    </template>
                </el-table-column>
            </el-table>
        </el-card>

        <!-- 筛选 -->
        <el-card shadow="never" class="box-card">
            <template #header>
                <div class="card-header"><span>伏笔列表</span></div>
            </template>

            <div class="filters">
                <el-select v-model="filters.status" placeholder="状态" clearable style="width: 130px">
                    <el-option label="待回收" value="pending" />
                    <el-option label="已回收" value="filled" />
                    <el-option label="已放弃" value="abandoned" />
                </el-select>
                <el-select v-model="filters.importance" placeholder="重要度" clearable style="width: 130px">
                    <el-option label="核心" value="critical" />
                    <el-option label="普通" value="normal" />
                    <el-option label="次要" value="minor" />
                </el-select>
                <el-input v-model.number="filters.minChapter" placeholder="起始章号" style="width: 120px" />
                <el-input v-model.number="filters.maxChapter" placeholder="结束章号" style="width: 120px" />
                <el-button type="primary" @click="handleSearch">查询</el-button>
                <el-button @click="handleReset">重置</el-button>
            </div>

            <el-table :data="items" v-loading="loadingList" style="width: 100%">
                <el-table-column prop="description" label="伏笔描述" min-width="280" show-overflow-tooltip />
                <el-table-column label="重要度" width="100">
                    <template #default="{ row }">
                        <el-tag size="small" :type="importanceType(row.importance)">
                            {{ importanceText(row.importance) }}
                        </el-tag>
                    </template>
                </el-table-column>
                <el-table-column label="状态" width="100">
                    <template #default="{ row }">
                        <el-tag size="small" :type="statusType(row.status)">{{ statusText(row.status) }}</el-tag>
                    </template>
                </el-table-column>
                <el-table-column prop="buried_chapter_number" label="埋设章" width="90" align="center" />
                <el-table-column prop="expected_resolve_chapter" label="预计回收" width="100" align="center" />
                <el-table-column prop="resolved_chapter_number" label="实际回收" width="100" align="center">
                    <template #default="{ row }">{{ row.resolved_chapter_number ?? '-' }}</template>
                </el-table-column>
                <el-table-column prop="notes" label="备注" min-width="140" show-overflow-tooltip />
                <el-table-column label="操作" width="190" fixed="right">
                    <template #default="{ row }">
                        <template v-if="row.status === 'pending'">
                            <el-button size="small" type="success" plain @click="openResolve(row)">回收</el-button>
                            <el-button size="small" type="info" plain @click="handleAbandon(row)">放弃</el-button>
                        </template>
                        <span v-else class="done-text">已处理</span>
                    </template>
                </el-table-column>
                <template #empty>
                    <el-empty description="暂无伏笔" :image-size="60" />
                </template>
            </el-table>

            <div class="pager">
                <el-pagination background layout="total, prev, pager, next, sizes" :total="total"
                    :page-size="filters.perPage" :current-page="filters.page" :page-sizes="[10, 20, 50]"
                    @current-change="handlePageChange" @size-change="handleSizeChange" />
            </div>
        </el-card>

        <!-- 标记回收 -->
        <el-dialog v-model="resolveDialog" title="标记伏笔已回收" width="480px" :close-on-click-modal="false">
            <el-form label-width="100px">
                <el-form-item label="伏笔">
                    <span class="pre-wrap">{{ currentForeshadow?.description }}</span>
                </el-form-item>
                <el-form-item label="回收章号">
                    <el-input-number v-model="resolveForm.resolved_chapter_number" :min="1" :controls="false" />
                </el-form-item>
                <el-form-item label="备注">
                    <el-input v-model="resolveForm.notes" type="textarea" :rows="3" placeholder="可选" />
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="resolveDialog = false">取消</el-button>
                <el-button type="primary" :loading="updating" @click="handleResolve">确认回收</el-button>
            </template>
        </el-dialog>
    </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, Refresh } from '@element-plus/icons-vue'
import { foreshadowApi } from '@/api/foreshadow'
import NovelNav from '@/components/NovelNav.vue'

const route = useRoute()
const router = useRouter()
const novelId = route.params.novelId

const loading = ref(false)
const loadingList = ref(false)
const items = ref([])
const total = ref(0)
const reminders = ref([])
const stats = ref({ total: 0, by_status: {}, by_importance: {}, unfilled_rate: 0, critical_unfilled: 0 })

const filters = ref({
    status: '',
    importance: '',
    minChapter: null,
    maxChapter: null,
    page: 1,
    perPage: 20
})

const resolveDialog = ref(false)
const updating = ref(false)
const currentForeshadow = ref(null)
const resolveForm = ref({ resolved_chapter_number: 1, notes: '' })

const IMPORTANCE_TEXT = { critical: '核心', normal: '普通', minor: '次要' }
const IMPORTANCE_TYPE = { critical: 'danger', normal: 'warning', minor: 'info' }
const STATUS_TEXT = { pending: '待回收', filled: '已回收', abandoned: '已放弃' }
const STATUS_TYPE = { pending: 'warning', filled: 'success', abandoned: 'info' }

const importanceText = (v) => IMPORTANCE_TEXT[v] || v || '-'
const importanceType = (v) => IMPORTANCE_TYPE[v] || 'info'
const statusText = (v) => STATUS_TEXT[v] || v || '-'
const statusType = (v) => STATUS_TYPE[v] || 'info'

function buildParams() {
    const params = { page: filters.value.page, per_page: filters.value.perPage }
    if (filters.value.status) params.status = filters.value.status
    if (filters.value.importance) params.importance = filters.value.importance
    if (filters.value.minChapter) params.min_chapter = filters.value.minChapter
    if (filters.value.maxChapter) params.max_chapter = filters.value.maxChapter
    return params
}

async function loadStats() {
    try {
        stats.value = await foreshadowApi.stats(novelId)
    } catch (e) {
        // 拦截器已提示
    }
}

async function loadList() {
    loadingList.value = true
    try {
        const data = await foreshadowApi.list(novelId, buildParams())
        items.value = data.items || []
        total.value = data.total || 0
    } catch (e) {
        // 拦截器已提示
    } finally {
        loadingList.value = false
    }
}

async function loadReminders() {
    try {
        reminders.value = await foreshadowApi.reminders(novelId)
    } catch (e) {
        // 拦截器已提示
    }
}

async function loadAll() {
    loading.value = true
    try {
        await Promise.all([loadStats(), loadList(), loadReminders()])
    } finally {
        loading.value = false
    }
}

function handleSearch() {
    filters.value.page = 1
    loadList()
}

function handleReset() {
    filters.value = { status: '', importance: '', minChapter: null, maxChapter: null, page: 1, perPage: 20 }
    loadList()
}

function handlePageChange(page) {
    filters.value.page = page
    loadList()
}

function handleSizeChange(size) {
    filters.value.perPage = size
    filters.value.page = 1
    loadList()
}

function openResolve(row) {
    currentForeshadow.value = row
    resolveForm.value = {
        resolved_chapter_number: row.expected_resolve_chapter || row.buried_chapter_number || 1,
        notes: row.notes || ''
    }
    resolveDialog.value = true
}

async function handleResolve() {
    if (!currentForeshadow.value) return
    if (!resolveForm.value.resolved_chapter_number) {
        ElMessage.warning('请填写回收章号')
        return
    }
    updating.value = true
    try {
        await foreshadowApi.updateStatus(currentForeshadow.value.id, {
            status: 'filled',
            resolved_chapter_number: resolveForm.value.resolved_chapter_number,
            notes: resolveForm.value.notes
        })
        ElMessage.success('已标记回收')
        resolveDialog.value = false
        await loadAll()
    } catch (e) {
        // 拦截器已提示
    } finally {
        updating.value = false
    }
}

async function handleAbandon(row) {
    try {
        await ElMessageBox.confirm('确定放弃这条伏笔？放弃后将不再提醒。', '放弃伏笔', {
            type: 'warning',
            confirmButtonText: '放弃',
            cancelButtonText: '取消'
        })
    } catch {
        return
    }
    try {
        await foreshadowApi.updateStatus(row.id, { status: 'abandoned' })
        ElMessage.success('已放弃')
        await loadAll()
    } catch (e) {
        // 拦截器已提示
    }
}

function goBack() {
    router.push(`/novels/${novelId}`)
}

onMounted(loadAll)
</script>

<style scoped>
.foreshadow-page {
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

.stats-row {
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 12px;
    margin-bottom: 16px;
}

.stat-card {
    text-align: center;
    background: #fff;
}

.stat-value {
    font-size: 24px;
    font-weight: bold;
    color: #303133;
}

.stat-value.warning {
    color: #e6a23c;
}

.stat-value.success {
    color: #67c23a;
}

.stat-value.info {
    color: #909399;
}

.stat-value.danger {
    color: #f56c6c;
}

.stat-label {
    margin-top: 4px;
    font-size: 12px;
    color: #909399;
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

.sub-hint {
    font-size: 12px;
    font-weight: normal;
    color: #909399;
}

.filters {
    display: flex;
    gap: 10px;
    margin-bottom: 14px;
    flex-wrap: wrap;
}

.pager {
    display: flex;
    justify-content: flex-end;
    margin-top: 14px;
}

.done-text {
    font-size: 12px;
    color: #909399;
}

.pre-wrap {
    white-space: pre-wrap;
    color: #606266;
}
</style>
