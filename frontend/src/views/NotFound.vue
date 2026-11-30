<template>
    <div class="not-found-page">
        <el-result icon="warning" title="页面不存在" sub-title="请检查访问地址是否正确">
            <template #extra>
                <el-button type="primary" @click="router.push('/novels')">返回小说列表</el-button>
            </template>
        </el-result>
    </div>
</template>

<script setup>
import { useRouter } from 'vue-router'

const router = useRouter()
</script>

<style scoped>
.not-found-page {
    padding: 40px 20px;
}
</style>
