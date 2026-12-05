import request from './request'
import { readSSE } from './ai'
export const chapterApi = {
    /* ---------- 基础 CRUD ---------- */

    /** 卷内章节列表（分页）→ {items,total,page,per_page,total_pages,next_chapter_number} */
    async listByVolume(volumeId, params = {}) {
        return request.get(`/chapters/volumes/${volumeId}/chapters`, { params })
    },

    /** 章节详情（阅读 + 编辑字段） */
    async get(chapterId) {
        return request.get(`/chapters/${chapterId}`)
    },

    /** 按卷 + 章号读取 */
    async getByNumber(volumeId, chapterNumber) {
        return request.get(`/chapters/volumes/${volumeId}/chapters/${chapterNumber}`)
    },

    /** 手动创建章节（chapter_number 自动递增）→ {id, chapter_number} */
    async create(volumeId, data) {
        // data: { title?, outline?, content? }
        return request.post(`/chapters/volumes/${volumeId}/chapters`, data)
    },

    /** 更新章节 */
    async update(chapterId, data) {
        return request.put(`/chapters/${chapterId}`, data)
    },

    /**
     * 安全删除章节
     * 默认先做影响分析，有风险时抛 BusinessError，data.report 为报告
     * @param {boolean} force 用户确认后强制删除
     */
    async remove(chapterId, force = false) {
        return request.delete(`/chapters/${chapterId}`, {
            params: force ? { force: true } : {}
        })
    },

    /* ---------- 阅读 ---------- */

    /** 段落分页阅读 */
    async paginated(chapterId, page = 1, perPage = 20) {
        return request.get(`/chapters/${chapterId}/paginated`, {
            params: { page, per_page: perPage }
        })
    },

    /** 目录树（卷 → 章） */
    async toc(novelId) {
        return request.get(`/chapters/novels/${novelId}/toc`)
    },

    /** 全书搜索（章节标题 / 章纲 / 正文） */
    async search(novelId, keyword, limit = 30) {
        return request.get(`/chapters/novels/${novelId}/search`, {
            params: { keyword, limit }
        })
    },

    /** 重大事件列表（分页）→ {items,total,page,per_page,total_pages} */
    async majorEvents(novelId, params = {}) {
        return request.get(`/chapters/novels/${novelId}/major-events`, { params })
    },

    /** 读取阅读进度 */
    async getReadingProgress(novelId) {
        return request.get(`/chapters/novels/${novelId}/reading-progress`)
    },

    /** 保存阅读进度 */
    async saveReadingProgress(novelId, chapterId, paragraphPosition) {
        return request.put(`/chapters/novels/${novelId}/reading-progress`, {
            chapter_id: chapterId,
            paragraph_position: paragraphPosition
        })
    },

    /* ---------- 章纲 ---------- */

    /** 读取章纲 */
    async getOutline(chapterId) {
        return request.get(`/chapters/${chapterId}/outline`)
    },

    /** 保存章纲 */
    async saveOutline(chapterId, outline) {
        return request.put(`/chapters/${chapterId}/outline`, { outline })
    },

    /** 一次生成整卷章节路线；默认不覆盖已有章纲和正文 */
    async generateOutlines(volumeId, chapterCount, model, useRemote = false, overwrite = false) {
        return request.post(`/chapters/volumes/${volumeId}/generate-outlines`, {
            chapter_count: chapterCount,
            model,
            use_remote: useRemote,
            overwrite
        })
    },

    /** AI 生成章纲（返回章纲对象，不含章节 ID） */
    async generateOutline(volumeId, chapterNumber, model, useRemote = false) {
        return request.post(
            `/chapters/volumes/${volumeId}/chapters/${chapterNumber}/generate-outline`,
            { model, use_remote: useRemote }
        )
    },

    /* ---------- AI 生成 ---------- */

    /**
     * AI 生成正文（约 3000 字，长耗时，可能数分钟）
     * → {title, content, word_count, target_chars, segments, model_calls, style_warnings[]}
     */
    async generateContent(chapterId, model, useRemote = false) {
        return request.post(`/chapters/${chapterId}/generate-content`, {
            model,
            use_remote: useRemote
        })
    },

    /**
     * 流式生成正文（SSE）
     * 事件依次为：
     *   {type:'segment_start', index}                      新段落开始
     *   {token}                                            正文片段
     *   {type:'segment_end', index, chars, discarded?}     段落结束（discarded 表示该段被丢弃）
     *   {type:'phase', phase:'cliffhanger'|'saving'}       收尾阶段
     *   {type:'done', done:true, result:{...}}             全部完成并已入库
     * @param {(evt:object)=>void} onEvent
     */
    async streamGenerateContent(chapterId, model, onEvent, signal, useRemote = false) {
        return readSSE(
            `/api/chapters/${chapterId}/generate-content/stream`,
            { model, use_remote: useRemote },
            { onEvent },
            signal
        )
    },

    /** AI 生成三种摘要（要求正文非空） */
    async generateSummary(chapterId, model, useRemote = false) {
        return request.post(`/chapters/${chapterId}/generate-summary`, {
            model,
            use_remote: useRemote
        })
    },

    /** AI 按要求改写全章 */
    async modify(chapterId, instruction, model, useRemote = false) {
        return request.post(`/chapters/${chapterId}/modify`, {
            instruction,
            model,
            use_remote: useRemote
        })
    },

    /** AI 改写选中段落 */
    async aiRewrite(chapterId, selectedText, instruction, model, useRemote = false) {
        return request.post(`/chapters/${chapterId}/ai-rewrite`, {
            selected_text: selectedText,
            instruction,
            model,
            use_remote: useRemote
        })
    },

    /** AI 编辑建议 */
    async aiSuggestions(chapterId, model, useRemote = false) {
        return request.get(`/chapters/${chapterId}/ai-suggestions`, {
            params: { model, use_remote: useRemote || undefined }
        })
    },

    /** AI 根据建议批量修改全文 */
    async applySuggestions(chapterId, model, suggestions, useRemote = false) {
        return request.post(`/chapters/${chapterId}/apply-suggestions`, {
            model,
            suggestions,
            use_remote: useRemote
        })
    },

    /** AI 一致性检查 */
    async checkConsistency(chapterId, model, useRemote = false) {
        return request.post(`/chapters/${chapterId}/check-consistency`, {
            model,
            use_remote: useRemote
        })
    },

    /** AI 定向修复某个一致性问题 */
    async fixConsistency(chapterId, model, issueDescription, suggestedFix, originalText = '', useRemote = false) {
        return request.post(`/chapters/${chapterId}/fix-consistency`, {
            model,
            issue_description: issueDescription,
            suggested_fix: suggestedFix,
            original_text: originalText,
            use_remote: useRemote
        })
    },

    /** AI 批量修复所有一致性问题 */
    async fixAllConsistency(chapterId, model, issues, useRemote = false) {
        return request.post(`/chapters/${chapterId}/fix-all-consistency`, {
            model,
            issues,
            use_remote: useRemote
        })
    },

    /** AI 味检测（纯规则，不调用模型）→ {score,grade,level,issues[],structural[],metrics[]} */
    async checkAiFlavor(chapterId) {
        return request.get(`/chapters/${chapterId}/ai-flavor`)
    },

    /** AI 味深度分析（调用模型）→ {verdict,score,samples[{quote,reason,rewrite}]} */
    async analyzeAiFlavor(chapterId, model, useRemote = false) {
        return request.post(`/chapters/${chapterId}/ai-flavor/analyze`, {
            model,
            use_remote: useRemote
        })
    },

    /** 一键去 AI 味：段落级定点重写并直接保存 → {content,before,after,rewritten} */
    async fixAiFlavor(chapterId, model, useRemote = false) {
        return request.post(`/chapters/${chapterId}/ai-flavor/fix`, {
            model,
            use_remote: useRemote
        })
    },

    /* ---------- 影响分析 / 版本 ---------- */

    /**
     * 修改/删除影响分析
     * @param {'modify'|'delete'} type
     */
    async impactAnalysis(chapterId, type = 'modify') {
        return request.get(`/chapters/${chapterId}/impact-analysis`, {
            params: { type }
        })
    },

    /** 版本历史 → [{id,version_number,operation,created_at,preview}] */
    async versions(chapterId) {
        return request.get(`/chapters/${chapterId}/versions`)
    },

    /** 回滚到指定版本 */
    async restore(chapterId, versionId) {
        return request.post(`/chapters/${chapterId}/restore`, { version_id: versionId })
    },

    /* ---------- 排序 / 系统 ---------- */

    /**
     * 章节重排
     * @param {number} volumeId
     * @param {number[]} order 必须恰好包含该卷全部章节 ID
     */
    async reorder(volumeId, order) {
        return request.put('/chapters/reorder', { volume_id: volumeId, order })
    },

    /** 手动触发数据库备份 */
    async backup() {
        return request.post('/chapters/system/backup')
    }
}