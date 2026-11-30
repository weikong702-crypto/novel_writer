import request from './request'

export const remoteApiApi = {
    async list() {
        return request.get('/remote_api_configs', { silent: true })
    },

    async get(configId) {
        return request.get(`/remote_api_configs/${configId}`, { silent: true })
    },

    async create(data) {
        return request.post('/remote_api_configs', data, { silent: true })
    },

    async update(configId, data) {
        return request.put(`/remote_api_configs/${configId}`, data, { silent: true })
    },

    async remove(configId) {
        return request.delete(`/remote_api_configs/${configId}`, { silent: true })
    },

    async fetchModels(apiBase = null, apiKey = null) {
        const body = {}
        if (apiBase) body.api_base = apiBase
        if (apiKey) body.api_key = apiKey
        return request.post('/remote_api_configs/models', body, { silent: true })
    }
}