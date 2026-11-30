import { defineStore } from 'pinia'
import { ref } from 'vue'
import { novelApi } from '@/api/novel'

export const useNovelStore = defineStore('novel', () => {
    const currentNovel = ref(null)
    const novels = ref([])

    async function fetchNovels() {
        novels.value = await novelApi.list()
    }

    async function selectNovel(id) {
        currentNovel.value = await novelApi.get(id)
    }

    return { currentNovel, novels, fetchNovels, selectNovel }
})