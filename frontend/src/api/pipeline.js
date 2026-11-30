import request from './request'

export const pipelineApi = {
    /**
     * 启动整卷生成 → {task_id}
     * @param {object} data { novel_id, volume_number?, model, auto_continue? }
     */
    async startVolume(data) {
        return request.post('/pipeline/pipelines/start-volume', data)
    },

    /** 轮询任务状态 */
    async getTask(taskId) {
        return request.get(`/pipeline/pipelines/${taskId}`)
    },

    /** 暂停（仅 pending / running 可暂停） */
    async pause(taskId) {
        return request.post(`/pipeline/pipelines/${taskId}/pause`)
    },

    /** 继续（仅 paused 可继续） */
    async resume(taskId) {
        return request.post(`/pipeline/pipelines/${taskId}/resume`)
    }
}