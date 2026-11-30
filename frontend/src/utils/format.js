/**
 * 格式化日期字符串
 * @param {string} dateStr ISO 格式日期
 * @returns {string} YYYY-MM-DD HH:mm
 */
export function formatDate(dateStr) {
    if (!dateStr) return '-'
    const d = new Date(dateStr)
    const pad = (n) => String(n).padStart(2, '0')
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/**
 * 取书名封面字：先跳过【实测】【演示】这类前缀标记，再取第一个有效字符
 * 例如「【实测】归墟剑主」→「归」，「《归墟剑主》」→「归」
 * @param {string} title 书名
 * @returns {string} 单个字符
 */
export function coverChar(title) {
    let text = (title || '').trim()
    // 括号内是标记且后面还有正文时，整段跳过（如【实测】归墟剑主）
    let m
    while ((m = text.match(/^[【\[（(]([^】\]）)]*)[】\]）)]/))) {
        const rest = text.slice(m[0].length).trim()
        if (!rest) break
        text = rest
    }
    const cleaned = text.replace(/[【】《》「」『』“”‘’（）()\[\]\s\-—_:：·.,，。!！?？]/g, '')
    return cleaned.slice(0, 1) || '书'
}