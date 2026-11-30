import request from './request'

export const characterApi = {
    /** 角色列表（分页）→ {items,total,page,per_page,total_pages} */
    async list(novelId, params = {}) {
        return request.get(`/characters/novels/${novelId}/characters`, { params })
    },

    /** 删除角色（连带快照/关系） */
    async remove(characterId) {
        return request.delete(`/characters/characters/${characterId}`)
    },

    /** 角色详情 */
    async get(characterId) {
        return request.get(`/characters/characters/${characterId}`)
    },

    /** 更新角色卡 */
    async update(characterId, data) {
        return request.put(`/characters/characters/${characterId}`, data)
    },

    /** 世界状态快照 */
    async worldSnapshot(novelId, upToChapter = null) {
        return request.get(`/characters/novels/${novelId}/world-snapshot`, {
            params: upToChapter ? { up_to_chapter: upToChapter } : {}
        })
    },

    /** 手动提取角色 */
    async extract(novelId, chapterId, model, useRemote = false) {
        return request.post(`/characters/novels/${novelId}/characters/extract`, {
            chapter_id: chapterId,
            model,
            use_remote: useRemote
        })
    },

    /** 角色一致性检查 */
    async checkConsistency(novelId, model, useRemote = false) {
        return request.post(
            `/characters/novels/${novelId}/characters/check-consistency`,
            { model, use_remote: useRemote }
        )
    },

    /** 物品/器灵列表（has_spirit: true/false 可选） */
    async listItems(novelId, params = {}) {
        return request.get(`/characters/novels/${novelId}/items`, { params })
    },

    /** 新增物品/器灵 */
    async createItem(novelId, data) {
        return request.post(`/characters/novels/${novelId}/items`, data)
    },

    /** 更新物品/器灵 */
    async updateItem(itemId, data) {
        return request.put(`/characters/items/${itemId}`, data)
    },

    /** 删除物品/器灵 */
    async removeItem(itemId) {
        return request.delete(`/characters/items/${itemId}`)
    }
}