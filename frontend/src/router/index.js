import { createRouter, createWebHashHistory } from 'vue-router'

const routes = [
    { path: '/', redirect: '/novels' },
    { path: '/novels', name: 'NovelList', component: () => import('@/views/NovelList.vue') },
    { path: '/inspiration', name: 'Inspiration', component: () => import('@/views/InspirationPage.vue') },
    { path: '/novels/:novelId', name: 'NovelDetail', component: () => import('@/views/NovelEditor.vue') },
    { path: '/novels/:novelId/volumes', name: 'VolumeList', component: () => import('@/views/VolumeManager.vue') },
    { path: '/novels/:novelId/chapters/:chapterId', name: 'ChapterReader', component: () => import('@/views/ChapterReader.vue') },
    { path: '/novels/:novelId/chapters/:chapterId/edit', name: 'ChapterEditor', component: () => import('@/views/ChapterEditor.vue') },
    { path: '/novels/:novelId/foreshadows', name: 'ForeshadowPanel', component: () => import('@/views/ForeshadowPanel.vue') },
    { path: '/novels/:novelId/characters', name: 'CharacterPanel', component: () => import('@/views/CharacterPanel.vue') },
    { path: '/novels/:novelId/pipeline', name: 'PipelineView', component: () => import('@/views/PipelineView.vue') },
    { path: '/settings', name: 'Settings', component: () => import('@/views/SettingsPage.vue') },
    { path: '/skills', name: 'SkillManager', component: () => import('@/views/SkillPage.vue') },
    { path: '/:pathMatch(.*)*', name: 'NotFound', component: () => import('@/views/NotFound.vue') }
]

const router = createRouter({
    history: createWebHashHistory(),
    routes
})

export default router