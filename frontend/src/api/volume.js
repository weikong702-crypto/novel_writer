import request from './request'

export const volumeApi = {
    /** 卷列表 → [{id,volume_number,title,summary,outline,chapter_count}] */
    async list(novelId) {
        return request.get(`/volumes/novels/${novelId}/volumes`)
    },

    /** 卷详情 */
    async get(volumeId) {
        return request.get(`/volumes/${volumeId}`)
    },

    /** 手动创建卷（volume_number 由后端自动递增，不要传） */
    async create(novelId, data) {
        // data: { title?, summary? }
        return request.post(`/volumes/novels/${novelId}/volumes`, data)
    },

    /** 更新卷 */
    async update(volumeId, data) {
        return request.put(`/volumes/${volumeId}`, data)
    },

    /** 删除卷（级联章节） */
    async remove(volumeId) {
        return request.delete(`/volumes/${volumeId}`)
    },

    /** 根据总纲批量规划草稿卷；已有卷不会被覆盖 */
    async plan(novelId, targetCount, model, useRemote = false) {
        return request.post(`/volumes/novels/${novelId}/plan`, {
            target_count: targetCount,
            model,
            use_remote: useRemote
        })
    },

    /** 确认人工检查后的卷纲，确认后才能生成章纲 */
    async confirm(volumeId) {
        return request.put(`/volumes/${volumeId}/confirm`)
    },

    /**
     * AI 生成卷纲（会创建卷记录）
     * 返回卷纲对象，不含卷 ID
     */
    async generateOutline(novelId, volumeNumber, model, useRemote = false) {
        return request.post(
            `/volumes/novels/${novelId}/volumes/${volumeNumber}/generate-outline`,
            { model, use_remote: useRemote }
        )
    },

    /** 读取卷纲 */
    async getOutline(volumeId) {
        return request.get(`/volumes/${volumeId}/outline`)
    },

    /** 保存卷纲 */
    async saveOutline(volumeId, outline) {
        return request.put(`/volumes/${volumeId}/outline`, { outline })
    },

    /** 生成卷级压缩摘要 */
    async compressSummary(volumeId, model, useRemote = false) {
        return request.post(`/volumes/${volumeId}/compress-summary`, {
            model,
            use_remote: useRemote
        })
    }
}