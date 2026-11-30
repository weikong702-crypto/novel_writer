import request, { downloadFile } from './request'

export const novelApi = {
    /** 小说列表 → [{id,title,summary,volume_count,chapter_count,created_at}] */
    async list(keyword = '') {
        const params = keyword ? { keyword } : {}
        return request.get('/novels', { params })
    },

    /** 小说详情 → {id,title,outline,setting,created_at,updated_at} */
    async get(novelId) {
        return request.get(`/novels/${novelId}`)
    },

    /** 创建小说 → {id,title} */
    async create(data) {
        // data: { title, outline?, setting? }
        return request.post('/novels', data)
    },

    /** 题材库（预设主题材/次题材） */
    async genres() {
        return request.get('/novels/meta/genres')
    },

    /** 榜单热门题材（后端缓存 6 小时，refresh 为 true 时强制刷新） */
    async genreTrends(refresh = false) {
        const params = refresh ? { refresh: 1 } : {}
        return request.get('/novels/meta/genres/trends', { params })
    },

    /** 灵感卡片：按题材生成创意方向（同题材同 seed 结果一致） */
    async inspirations(genre, seed = 0, count = 3) {
        return request.get('/novels/meta/inspirations', { params: { genre, seed, count } })
    },

    /** 更新小说 */
    async update(novelId, data) {
        return request.put(`/novels/${novelId}`, data)
    },

    /** 删除小说（级联清理） */
    async remove(novelId) {
        return request.delete(`/novels/${novelId}`)
    },

    /**
     * AI 生成总纲（长耗时）
     * @returns {main_plot, volumes[], character_growth[], key_nodes[]}
     */
    async generateOutline(novelId, model, useRemote = false) {
        return request.post(`/novels/${novelId}/generate-outline`, {
            model,
            use_remote: useRemote
        })
    },

    /** 使用统一故事上下文与激活 Skill 调整世界观或总纲 */
    async polish(novelId, data) {
        return request.post(`/novels/${novelId}/polish`, data)
    },

    /** 读取总纲 → string */
    async getOutline(novelId) {
        return request.get(`/novels/${novelId}/outline`)
    },

    /** 保存总纲 */
    async saveOutline(novelId, outline) {
        return request.put(`/novels/${novelId}/outline`, { outline })
    },

    /** 下载 TXT（整本或指定卷） */
    async download(novelId, volumeId = null) {
        const params = volumeId ? { volume_id: volumeId } : {}
        const suffix = volumeId ? `_卷${volumeId}` : ''
        return downloadFile(`/novels/${novelId}/download`, `novel_${novelId}${suffix}.txt`, params)
    }
}