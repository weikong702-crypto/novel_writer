import request from './request'

export const foreshadowApi = {
    /**
     * 分页列表
     * @param {object} params { status?, importance?, min_chapter?, max_chapter?, page?, per_page? }
     */
    async list(novelId, params = {}) {
        return request.get(`/foreshadows/novels/${novelId}/foreshadows`, { params })
    },

    /** 统计 → {total, by_status, by_importance, unfilled_rate, critical_unfilled} */
    async stats(novelId) {
        return request.get(`/foreshadows/novels/${novelId}/foreshadows/stats`)
    },

    /** 待回收提醒 */
    async reminders(novelId, currentChapter = null) {
        return request.get(`/foreshadows/novels/${novelId}/foreshadows/reminders`, {
            params: currentChapter ? { current_chapter: currentChapter } : {}
        })
    },

    /**
     * 更新伏笔状态
     * @param {number} foreshadowId
     * @param {{status:'filled'|'abandoned', resolved_chapter_number?:number, notes?:string}} data
     */
    async updateStatus(foreshadowId, data) {
        return request.put(`/foreshadows/foreshadows/${foreshadowId}`, data)
    }
}