import request from './request'

/**
 * 读取 SSE 流（浏览器原生 fetch + ReadableStream）
 * @param {string} url
 * @param {object} data 请求体
 * @param {{onToken?:Function, onThinking?:Function, onDone?:Function, onEvent?:Function}} handlers
 * @param {AbortSignal} [signal]
 */
export async function readSSE(url, data, handlers = {}, signal) {
    const resp = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
        signal
    })

    const contentType = resp.headers.get('content-type') || ''
    if (!contentType.includes('text/event-stream')) {
        // 参数错误等场景后端返回 JSON 信封
        const body = await resp.json().catch(() => ({}))
        throw new Error(body.msg || `流式请求失败（HTTP ${resp.status}）`)
    }

    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    let finished = false

    try {
        // 收到 done 后继续把响应体读完，避免浏览器把未读完的请求记为 ERR_ABORTED
        while (true) {
            const { done, value } = await reader.read()
            if (done) break
            buf += decoder.decode(value, { stream: true })
            // 兼容中间代理把换行规范化为 \r\n 的情况
            buf = buf.replace(/\r\n/g, '\n')
            const parts = buf.split('\n\n')
            buf = parts.pop()
            for (const part of parts) {
                if (finished) continue
                const line = part.split('\n').find((l) => l.startsWith('data:'))
                if (!line) continue
                const raw = line.slice(5).trim()
                if (!raw) continue
                let evt
                try {
                    evt = JSON.parse(raw)
                } catch {
                    continue
                }
                if (evt.error) throw new Error(evt.error)
                handlers.onEvent?.(evt)
                if (evt.thinking) {
                    handlers.onThinking?.(evt.thinking)
                } else if (evt.token) {
                    handlers.onToken?.(evt.token)
                } else if (evt.done) {
                    finished = true
                    handlers.onDone?.(evt)
                }
            }
        }
    } catch (e) {
        reader.cancel().catch(() => {})
        throw e
    }

    // 连接正常结束但没有收到完成信号，说明流被截断，不能当作成功
    if (!finished) {
        throw new Error('连接中断，未收到完成信号')
    }
}

/** 流式生成纯文本（/api/ai/stream），逐 token 回调 */
export function streamGenerate(data, handlers = {}, signal) {
    return readSSE('/api/ai/stream', data, handlers, signal)
}

export const aiApi = {
    /** 获取本地 Ollama 模型名列表 → string[] */
    async getLocalModels() {
        return request.get('/ai/models')
    },

    /** 测试模型可用性 */
    async testModel(model) {
        return request.post('/ai/test-model', { model })
    },

    /**
     * 通用生成（模型自测用）
     * @param {{prompt:string, model:string, system_prompt?:string, schema?:object}} data
     */
    async generate(data) {
        return request.post('/ai/generate', data)
    },

    /** 立即卸载本地模型，释放显存降温 */
    async unloadModels() {
        return request.post('/ai/unload', {})
    },

    /** 流式生成，逐 token 回调 */
    streamGenerate
}
