<template>
    <div class="skill-page">
        <div class="page-header">
            <el-button :icon="ArrowLeft" @click="router.push('/novels')">返回小说列表</el-button>
            <div class="title-group">
                <h1>Skill 管理</h1>
                <span class="page-desc">管理写作 Skill 版本、切换激活版本并查看生成反馈</span>
            </div>
        </div>

        <SkillManager />
    </div>
</template>

<script setup>
import { useRouter } from 'vue-router'
import { ArrowLeft } from '@element-plus/icons-vue'
import SkillManager from '@/components/SkillManager.vue'

const router = useRouter()
</script>

<style scoped>
.skill-page {
    padding: 24px;
    background-color: #f0f2f5;
    min-height: calc(100vh - 56px);
}

.page-header {
    display: flex;
    align-items: center;
    gap: 16px;
    margin-bottom: 16px;
}

.page-header h1 {
    margin: 0;
    font-size: 20px;
    color: #303133;
}

.title-group {
    display: flex;
    align-items: baseline;
    gap: 12px;
}

.page-desc {
    font-size: 13px;
    color: #909399;
}
</style>
