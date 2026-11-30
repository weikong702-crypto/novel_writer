import request from './request'

export const skillApi = {
    /** 版本列表 */
    async list() {
        return request.get('/skills')
    },

    /** 版本详情（含完整 sections） */
    async detail(id) {
        return request.get(`/skills/${id}`)
    },

    /** 新建版本（可从 base_version_id 复制） */
    async create(data) {
        return request.post('/skills', data)
    },

    /** 编辑 draft 版本 */
    async update(id, data) {
        return request.put(`/skills/${id}`, data)
    },

    /** 激活 / 回滚 */
    async activate(id) {
        return request.post(`/skills/${id}/activate`)
    },

    /** 删除 draft/archived 版本 */
    async remove(id) {
        return request.delete(`/skills/${id}`)
    },

    /** 与另一版本对比 */
    async diff(id, withId) {
        return request.get(`/skills/${id}/diff`, { params: { with: withId } })
    },

    /** 导出 markdown */
    async exportMarkdown(id) {
        return request.get(`/skills/${id}/export`)
    },

    /** 从 markdown 导入 */
    async importMarkdown(data) {
        return request.post('/skills/import', data)
    },

    /** section 与标签元数据 */
    async meta() {
        return request.get('/skills/labels')
    },

    /** 反馈日志分页查询 */
    async feedback(params = {}) {
        return request.get('/skills/feedback', { params })
    },

    /** 反馈聚合统计 */
    async feedbackStats() {
        return request.get('/skills/feedback/stats')
    },

    /** 给反馈日志打标签 */
    async tagFeedback(id, label) {
        return request.put(`/skills/feedback/${id}`, { feedback_label: label })
    }
}
