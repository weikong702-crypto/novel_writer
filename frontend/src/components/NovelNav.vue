<template>
    <nav class="novel-nav">
        <router-link :to="`/novels/${novelId}`" class="item" :class="{ active: active === 'detail' }">
            小说详情
        </router-link>
        <router-link v-if="writingMode === 'short' && contentChapterId"
            :to="`/novels/${novelId}/chapters/${contentChapterId}/edit`" class="item"
            :class="{ active: active === 'content' }">
            短篇正文
        </router-link>
        <router-link v-if="writingMode !== 'short'" :to="`/novels/${novelId}/volumes`" class="item" :class="{ active: active === 'volumes' }">
            目录 / 卷章
        </router-link>
        <router-link v-if="writingMode !== 'short'" :to="`/novels/${novelId}/characters`" class="item" :class="{ active: active === 'characters' }">
            角色
        </router-link>
        <router-link v-if="writingMode !== 'short'" :to="`/novels/${novelId}/foreshadows`" class="item" :class="{ active: active === 'foreshadows' }">
            伏笔
        </router-link>
        <router-link v-if="writingMode !== 'short'" :to="`/novels/${novelId}/pipeline`" class="item" :class="{ active: active === 'pipeline' }">
            整卷生成
        </router-link>
    </nav>
</template>

<script setup>
defineProps({
    novelId: { type: [String, Number], required: true },
    active: { type: String, default: '' },
    writingMode: { type: String, default: 'long' },
    contentChapterId: { type: [String, Number], default: null }
})
</script>

<style scoped>
/* 不再跟随屏幕悬浮，作为页面内的分段导航，随内容自然滚动 */
.novel-nav {
    display: flex;
    align-items: center;
    gap: 6px;
    width: fit-content;
    max-width: 100%;
    padding: 6px;
    margin: 0 0 20px;
    background-color: #fff;
    border: 1px solid #e4e7ed;
    border-radius: 10px;
    box-sizing: border-box;
    overflow-x: auto;
}

.item {
    flex: 0 0 auto;
    padding: 8px 18px;
    border-radius: 7px;
    font-size: 14px;
    color: #606266;
    text-decoration: none;
    white-space: nowrap;
    transition: all 0.15s;
}

.item:hover {
    color: #409eff;
    background-color: #f5f7fa;
}

.item.active {
    color: #fff;
    background-color: #409eff;
    font-weight: 600;
    box-shadow: 0 2px 6px rgba(64, 158, 255, 0.3);
}

@media (max-width: 640px) {
    .novel-nav {
        width: 100%;
    }
}
</style>
