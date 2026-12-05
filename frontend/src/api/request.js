import axios from 'axios'
import { ElMessage } from 'element-plus'

/** 业务错误（后端 code !== 200 时抛出） */
export class BusinessError extends Error {
    constructor(code, message, data) {
        super(message)
        this.name = 'BusinessError'
        this.code = code
        this.data = data
    }
}

const instance = axios.create({
    baseURL: '/api',
    timeout: 600000, // 10 分钟：AI 生成接口可能非常慢
    headers: { 'Content-Type': 'application/json' }
})

instance.interceptors.response.use(
    (response) => {
        // 二进制响应（下载）直接放行，交给 downloadFile 处理
        if (response.config.responseType === 'blob') {
            return response
        }

        const body = response.data
        if (body && typeof body === 'object' && 'code' in body) {
            if (body.code !== 200) {
                if (!response.config.silent) {
                    ElMessage.error(body.msg || '请求失败')
                }
                return Promise.reject(new BusinessError(body.code, body.msg, body.data))
            }
            return body.data
        }
        // 非信封格式，原样返回
        return body
    },
    (error) => {
        if (!error.config?.silent) {
            const data = error.response?.data
            const serverMessage = data && typeof data === 'object' ? data.msg : ''
            const msg = error.code === 'ECONNABORTED'
                ? '请求超时，请稍后重试；流式生成已写入的内容可作为草稿保留'
                : serverMessage || (error.response?.status >= 500
                    ? '服务暂时不可用，请稍后重试；已保存的内容不会受影响'
                    : '请求未完成，请检查网络连接后重试')
            ElMessage.error(msg)
        }
        return Promise.reject(error)
    }
)

/**
 * 下载文件（TXT 等）
 * @param {string} path  相对路径，如 `/novels/1/download`
 * @param {string} filename 保存的文件名
 * @param {object} params 查询参数
 */
export async function downloadFile(path, filename, params = {}) {
    const res = await instance.get(path, { responseType: 'blob', params })
    const contentType = res.headers['content-type'] || ''

    // 后端出错时会返回 JSON（被包装成 blob），需要还原成业务错误
    if (contentType.includes('application/json')) {
        const text = await res.data.text()
        try {
            const body = JSON.parse(text)
            ElMessage.error(body.msg || '下载失败')
            throw new BusinessError(body.code, body.msg, body.data)
        } catch (e) {
            if (e instanceof BusinessError) throw e
            throw new BusinessError(500, '下载失败：响应格式异常')
        }
    }

    // 优先使用后端 Content-Disposition 里的文件名（含中文小说名），
    // 否则浏览器会用前端兜底名，导致下载下来是 novel_36.txt 这种。
    const serverName = filenameFromDisposition(res.headers['content-disposition'])
    const url = URL.createObjectURL(res.data)
    const a = document.createElement('a')
    a.href = url
    a.download = serverName || filename
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
}

function filenameFromDisposition(disposition) {
    if (!disposition) return ''
    const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition)
    if (encoded) {
        try {
            return decodeURIComponent(encoded[1].trim())
        } catch (e) {
            return ''
        }
    }
    const plain = /filename="?([^";]+)"?/i.exec(disposition)
    return plain ? plain[1].trim() : ''
}

export default instance