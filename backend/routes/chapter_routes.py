import json
from flask import request
from loguru import logger
from sqlalchemy import func, or_
from models import Chapter, Volume, Novel
from config import db
from utils.response import success, error
from agents.chapter_agent import generate_chapter_outline, generate_batch_chapter_outlines
from services.ai_service import AIServiceError, call_ollama, make_stream_response, friendly_ai_error
from . import chapter_bp
from agents import generate_summary, safe_delete_chapter, analyze_change_impact, modify_chapter
from utils.version_manager import restore_from_version, save_version
from utils.backup import create_backup
from agents import generate_content, iter_generate_content
from agents.short_content_agent import generate_short_content, iter_generate_short_content
from models.novel import ChapterVersion, MajorEvent, ReadingProgress
from services.consistency_checker import check_chapter_consistency, apply_consistency_fix
from services.style_checker import check_ai_flavor, fix_ai_flavor, analyze_ai_flavor
from services.skill_service import record_feedback, get_section
from services.story_context import build_story_context
from utils.locks import try_chapter_lock, release_chapter_lock

# 获取指定小说章节信息
def _chapter_full_dict(chapter, include_nav=True):
    novel = chapter.volume.novel if chapter.volume else None
    is_short = bool(novel and (novel.writing_mode or 'long') == 'short')
    data = {
        'id': chapter.id,
        'chapter_id': chapter.id,
        'novel_id': novel.id if novel else None,
        'writing_mode': 'short' if is_short else 'long',
        'target_words': novel.target_words if is_short else None,
        'volume_id': chapter.volume_id,
        'volume_title': '' if is_short else (
            (chapter.volume.title or f'第{chapter.volume.volume_number}卷')
            if chapter.volume else ''),
        'chapter_number': chapter.chapter_number,
        'title': novel.title if is_short else (chapter.title or f'第{chapter.chapter_number}章'),
        'novel_title': novel.title if novel else '',
        'novel_outline_ready': bool((novel.outline or '').strip()) if is_short else None,
        'outline': chapter.outline or '',
        'content': chapter.content or '',
        'status': chapter.status,
        'detailed_summary': chapter.detailed_summary or '',
        'medium_summary': chapter.medium_summary or '',
        'condensed_summary': chapter.condensed_summary or '',
        'cliffhanger': '' if is_short else (chapter.cliffhanger or ''),
        'word_count': len(chapter.content) if chapter.content else 0,
    }
    if include_nav:
        prev_chapter, next_chapter = _neighbor_chapters(chapter)
        data.update({
            'prev_chapter_id': prev_chapter.id if prev_chapter else None,
            'next_chapter_id': next_chapter.id if next_chapter else None,
            'prev_chapter_title': (
                f'第{prev_chapter.chapter_number}章 {prev_chapter.title or ""}'.strip()
            ) if prev_chapter else None,
            'next_chapter_title': (
                f'第{next_chapter.chapter_number}章 {next_chapter.title or ""}'.strip()
            ) if next_chapter else None,
        })
    return data

# 获取指定小说章节相邻章节信息
def _neighbor_chapters(chapter):
    """同卷内按章号取相邻章，卷边界再跨到紧邻卷的首尾章。"""
    if chapter.volume and chapter.volume.novel and \
            (chapter.volume.novel.writing_mode or 'long') == 'short':
        return None, None
    prev_chapter = Chapter.query.filter(
        Chapter.volume_id == chapter.volume_id,
        Chapter.chapter_number == chapter.chapter_number - 1
    ).first()
    next_chapter = Chapter.query.filter(
        Chapter.volume_id == chapter.volume_id,
        Chapter.chapter_number == chapter.chapter_number + 1
    ).first()

    volume = chapter.volume
    if not volume:
        return prev_chapter, next_chapter

    if not next_chapter:
        next_volume = Volume.query.filter(
            Volume.novel_id == volume.novel_id,
            Volume.volume_number == volume.volume_number + 1
        ).first()
        if next_volume:
            next_chapter = Chapter.query.filter_by(volume_id=next_volume.id)\
                .order_by(Chapter.chapter_number).first()

    if not prev_chapter:
        prev_volume = Volume.query.filter(
            Volume.novel_id == volume.novel_id,
            Volume.volume_number == volume.volume_number - 1
        ).first()
        if prev_volume:
            prev_chapter = Chapter.query.filter_by(volume_id=prev_volume.id)\
                .order_by(Chapter.chapter_number.desc()).first()

    return prev_chapter, next_chapter


# 一次生成已确认卷的完整章节路线
@chapter_bp.route('/volumes/<int:volume_id>/generate-outlines', methods=['POST'])
def generate_batch_chapter_outlines_route(volume_id):
    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')
    if volume.novel and (volume.novel.writing_mode or 'long') == 'short':
        return error('短篇作品无需生成章节大纲，请直接编辑完整短篇大纲')
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    if not model:
        return error('必须指定模型名称')

    try:
        result = generate_batch_chapter_outlines(
            volume_id,
            data.get('chapter_count'),
            model,
            use_remote=data.get('use_remote', False),
            overwrite=data.get('overwrite', False),
        )
        return success({
            **result,
            'items': [_chapter_full_dict(ch, include_nav=False) for ch in result['items']],
        }, '整卷章节大纲生成成功，请逐章检查后再生成正文')
    except (TypeError, ValueError) as e:
        db.session.rollback()
        return error(str(e) or '章纲参数不正确')
    except AIServiceError:
        db.session.rollback()
        return error('整卷章纲生成失败，请检查模型服务后重试；已有章节不会受影响')
    except Exception:
        db.session.rollback()
        logger.exception('批量生成章纲失败')
        return error('整卷章纲保存失败，请刷新后重试；已有正文不会受影响', 500)


# 为指定卷的指定章节生成章节大纲
@chapter_bp.route('/volumes/<int:volume_id>/chapters/<int:chapter_number>/generate-outline', methods=['POST'])
def generate_chapter_outline_route(volume_id, chapter_number):
    """为指定卷的指定章节生成章节大纲"""
    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')
    if volume.novel and (volume.novel.writing_mode or 'long') == 'short':
        return error('短篇作品无需生成章节大纲，请直接编辑完整短篇大纲')
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    use_remote = data.get('use_remote', False)
    if not model:
        return error('必须指定模型名称')

    try:
        outline = generate_chapter_outline(volume_id, chapter_number, model, use_remote=use_remote)
        return success(outline, '章节大纲生成成功')
    except ValueError as e:
        return error(str(e))
    except AIServiceError:
        logger.exception('生成章纲失败')
        return error('章纲生成失败，请检查模型服务后重试；已有章纲不受影响')


# 为指定章节生成摘要
@chapter_bp.route('/<int:chapter_id>/generate-summary', methods=['POST'])
def generate_chapter_summary(chapter_id):
    """为指定章节生成摘要"""
    chapter = Chapter.query.get(chapter_id)
    if chapter and chapter.volume and chapter.volume.novel and \
            (chapter.volume.novel.writing_mode or 'long') == 'short':
        return error('短篇作品无需生成章节摘要')
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    use_remote = data.get('use_remote', False)
    if not model:
        return error('必须指定模型名称')

    try:
        summary = generate_summary(chapter_id, model, use_remote=use_remote)
        return success(summary, '摘要生成成功')
    except ValueError as e:
        return error(str(e))
    except AIServiceError:
        logger.exception('生成摘要失败')
        return error('摘要生成失败，请检查模型服务后重试；正文不受影响')


# 分析章节修改/删除前的影响
@chapter_bp.route('/<int:chapter_id>/impact-analysis', methods=['GET'])
def chapter_impact_analysis(chapter_id):
    """修改/删除前的影响分析"""
    change_type = request.args.get('type', 'modify')
    try:
        report = analyze_change_impact(chapter_id, change_type)
        return success(report)
    except ValueError as e:
        return error(str(e))


# 修改章节正文
@chapter_bp.route('/<int:chapter_id>/modify', methods=['POST'])
def modify_chapter_route(chapter_id):
    """AI 修改章节正文"""
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    instruction = (data.get('instruction') or '').strip()
    use_remote = data.get('use_remote', False)
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    is_short = bool(chapter.volume and chapter.volume.novel and
                    (chapter.volume.novel.writing_mode or 'long') == 'short')
    if not model:
        return error('必须指定模型名称')
    if not instruction and not is_short:
        return error('必须提供修改要求')

    try:
        result = modify_chapter(chapter_id, instruction, model, use_remote=use_remote)
        message = ('润色候选已生成，请确认后保存' if result.get('requires_confirmation')
                   else '修改成功')
        return success(result, message)
    except ValueError as e:
        return error(str(e))
    except AIServiceError:
        db.session.rollback()
        logger.exception('AI 修改/润色失败')
        return error('短篇润色失败，请检查模型服务后重试；正文未被修改' if is_short
                     else 'AI 修改失败，请检查模型服务后重试；正文未被修改')
    except Exception:
        db.session.rollback()
        logger.exception('AI 修改/润色异常')
        return error('修改未完成，请稍后重试；正文未被修改', 500)


# 安全删除章节
@chapter_bp.route('/<int:chapter_id>', methods=['DELETE'])
def delete_chapter_route(chapter_id):
    """安全删除章节"""
    force = request.args.get('force', 'false').lower() == 'true'
    chapter = Chapter.query.get(chapter_id)
    novel_id = chapter.volume.novel_id if chapter and chapter.volume else None
    if chapter and chapter.volume and \
            (chapter.volume.novel.writing_mode or 'long') == 'short':
        return error('短篇正文不可单独删除；如需删除，请删除整部作品')
    try:
        result = safe_delete_chapter(chapter_id, force=force)
        if not result["deleted"]:
            return error(result["reason"], data=result["report"])
        record_feedback('delete', novel_id=novel_id, chapter_id=chapter_id,
                        input_text=(chapter.title if chapter else '') or '')
        return success(result, '删除成功')
    except ValueError as e:
        return error(str(e))


# 恢复章节指定版本
@chapter_bp.route('/<int:chapter_id>/restore', methods=['POST'])
def restore_chapter(chapter_id):
    """恢复到指定版本"""
    data = request.get_json(silent=True) or {}
    version_id = data.get('version_id')
    if not version_id:
        return error('必须提供 version_id')

    try:
        version = ChapterVersion.query.get(version_id)
        if not version:
            raise ValueError("版本不存在")
        if version.chapter_id is not None and version.chapter_id != chapter_id:
            raise ValueError("该版本不属于当前章节")
        chapter = restore_from_version(version_id)
        record_feedback(
            'rollback',
            novel_id=chapter.volume.novel_id if chapter.volume else None,
            chapter_id=chapter.id,
            input_text=f'version_id={version_id}',
            output_text=(chapter.content or '')[:2000],
            word_count=len(chapter.content or ''),
        )
        return success({
            'chapter_id': chapter.id,
            'title': chapter.title,
            'version_id': version_id
        }, '恢复成功')
    except ValueError as e:
        return error(str(e))


# 获取章节的所有版本历史
@chapter_bp.route('/<int:chapter_id>/versions', methods=['GET'])
def get_chapter_versions(chapter_id):
    """获取章节的所有版本历史"""
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    versions = ChapterVersion.query.filter_by(chapter_id=chapter_id)\
        .order_by(ChapterVersion.version_number.desc()).all()
    return success([{
        'id': v.id,
        'version_number': v.version_number,
        'operation': v.operation,
        'created_at': v.created_at.strftime('%Y-%m-%d %H:%M:%S') if v.created_at else '',
        'preview': (v.content[:100] + '...') if v.content else ''
    } for v in versions])

# 手动触发备份
@chapter_bp.route('/system/backup', methods=['POST'])
def trigger_backup():
    """手动触发备份"""
    try:
        filepath = create_backup()
        return success({'filepath': filepath}, '备份成功')
    except Exception as e:
        return error(f'备份失败: {str(e)}')

# 为指定章节生成正文
@chapter_bp.route('/<int:chapter_id>/generate-content', methods=['POST'])
def generate_chapter_content(chapter_id):
    """为指定章节生成正文"""
    acquired, _lock = try_chapter_lock(chapter_id, timeout=3)
    if not acquired:
        return error('该章节正在生成中，请稍后再试', code=409)

    data = request.get_json(silent=True) or {}
    model = data.get('model')
    use_remote = data.get('use_remote', False)
    style_rewrite = data.get('style_rewrite', True)
    if not model:
        release_chapter_lock(chapter_id)
        return error('必须指定模型名称')

    chapter = Chapter.query.get(chapter_id)
    is_short = bool(chapter and chapter.volume and
                    (chapter.volume.novel.writing_mode or 'long') == 'short')
    try:
        generator = generate_short_content if is_short else generate_content
        content = generator(chapter_id, model, use_remote=use_remote, style_rewrite=style_rewrite)
        return success(content, '短篇正文生成成功' if is_short else '正文生成成功')
    except ValueError as e:
        return error(str(e))
    except AIServiceError as e:
        if is_short:
            db.session.rollback()
            logger.warning(f'短篇正文生成失败: {e}')
            return error('短篇正文生成失败，已保留当前草稿，请检查模型服务后重试')
        logger.exception('生成正文失败')
        return error('正文生成失败，请检查模型服务后重试；已保存内容不受影响')
    except Exception:
        db.session.rollback()
        logger.exception('生成正文失败')
        return error('正文保存失败，已生成的草稿会保留，请刷新后重试', 500)
    finally:
        release_chapter_lock(chapter_id)


# 流式生成章节正文（SSE）：逐字推送，结束后照旧校验并入库
@chapter_bp.route('/<int:chapter_id>/generate-content/stream', methods=['POST'])
def generate_chapter_content_stream(chapter_id):
    acquired, _lock = try_chapter_lock(chapter_id, timeout=3)
    if not acquired:
        return error('该章节正在生成中，请稍后再试', code=409)

    data = request.get_json(silent=True) or {}
    model = data.get('model')
    use_remote = data.get('use_remote', False)
    style_rewrite = data.get('style_rewrite', True)
    if not model:
        release_chapter_lock(chapter_id)
        return error('必须指定模型名称')
    if use_remote:
        release_chapter_lock(chapter_id)
        return error('远程 API 暂不支持流式输出，请使用普通生成接口')

    chapter = Chapter.query.get(chapter_id)
    is_short = bool(chapter and chapter.volume and
                    (chapter.volume.novel.writing_mode or 'long') == 'short')

    def sse_events():
        try:
            generator = iter_generate_short_content if is_short else iter_generate_content
            for event in generator(chapter_id, model, stream=True, style_rewrite=style_rewrite):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except ValueError as e:
            db.session.rollback()
            yield f"data: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"
        except AIServiceError as e:
            db.session.rollback()
            logger.warning(f'流式正文生成失败: {e}')
            message = ('短篇正文生成中断，已保留当前草稿，请检查模型服务后重试' if is_short
                       else 'AI 正文生成失败，已生成的内容已保存为草稿，请检查模型服务后重试')
            yield f"data: {json.dumps({'error': message}, ensure_ascii=False)}\n\n"
        except Exception:
            db.session.rollback()
            logger.exception('流式生成正文失败')
            yield f"data: {json.dumps({'error': '生成过程中断，已生成的内容已保存为草稿，请刷新后重试'}, ensure_ascii=False)}\n\n"
        finally:
            release_chapter_lock(chapter_id)

    return make_stream_response(sse_events())

# AI改写指定章节指定段落
@chapter_bp.route('/<int:chapter_id>/ai-rewrite', methods=['POST'])
def ai_rewrite_segment(chapter_id):
    """AI改写指定段落"""
    data = request.get_json(silent=True) or {}
    selected_text = data.get('selected_text') or data.get('segment')
    instruction = data.get('instruction', '润色这段文字，使其更流畅')
    model = data.get('model')
    use_remote = data.get('use_remote', False)
    if not selected_text or not model:
        return error('缺少必要参数')

    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    novel = chapter.volume.novel if chapter.volume else None
    is_short = bool(novel and (novel.writing_mode or 'long') == 'short')
    section_key = 'short.polish' if is_short else 'modify.content'
    if is_short:
        prompt = get_section('short.polish').format(
            story_context=build_story_context(novel),
            original_content=selected_text,
            instruction=instruction,
        )
    else:
        prompt = f"""请根据要求改写下面这段小说正文，保持风格一致。

原文：
{selected_text}

改写要求：{instruction}

只输出改写后的内容，不要任何额外文字。"""

    try:
        result = call_ollama(prompt=prompt, model=model, temperature=0, json_mode=False,
                             use_remote=use_remote, remote_max_tokens=3000,
                             extra_options={'num_predict': 3000})
        rewritten = result if isinstance(result, str) else str(result)
        record_feedback(
            'rewrite',
            novel_id=novel.id if novel else None,
            chapter_id=chapter_id,
            section_key=section_key,
            input_text=selected_text,
            output_text=rewritten,
            word_count=len(rewritten),
        )
        return success({'rewritten': rewritten})
    except AIServiceError:
        logger.exception('段落润色失败')
        return error('这段内容润色失败，请检查模型服务后重试；正文未被修改', 500)
    except Exception:
        logger.exception('段落润色异常')
        return error('润色未完成，请稍后重试；正文未被修改', 500)

# AI分析指定章节并提出修改建议
@chapter_bp.route('/<int:chapter_id>/ai-suggestions', methods=['GET'])
def ai_suggestions(chapter_id):
    """AI分析本章并提出修改建议"""
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')

    model = request.args.get('model')
    use_remote = request.args.get('use_remote', 'false').lower() == 'true'
    if not model:
        return error('必须指定模型')

    prompt = f"""你是一位资深小说编辑。请阅读下面这一章正文，给出具体的修改建议。

    【正文】
    {(chapter.content or '')[:6000]}

    请从以下角度分析：
    1. 节奏问题（哪里太拖沓或太快）
    2. 对话问题（哪里不够自然）
    3. 逻辑漏洞（哪里有矛盾或不合理）
    4. 描写不足（哪里需要更多细节）
    5. 伏笔遗漏（哪里应该埋下伏笔）

    输出格式：JSON数组，每个元素包含 "issue_type", "location", "suggestion" 三个字段。"""

    schema = {
        "type": "array",
        "items": {
            "type": "object",
            "required": ["issue_type", "location", "suggestion"],
            "properties": {
                "issue_type": {"type": "string"},
                "location": {"type": "string"},
                "suggestion": {"type": "string"}
            }
        }
    }

    try:
        result = call_ollama(prompt=prompt, schema=schema, model=model, temperature=0, use_remote=use_remote)
        if not isinstance(result, list):
            logger.warning(f"AI建议返回类型异常: {type(result).__name__}")
            result = []
        cleaned = []
        for it in result:
            if not isinstance(it, dict):
                continue
            cleaned.append({
                "issue_type": str(it.get('issue_type', '') or '')[:50],
                "location": str(it.get('location', '') or '')[:100],
                "suggestion": str(it.get('suggestion', '') or '')[:500],
            })
        return success(cleaned)
    except AIServiceError as e:
        logger.warning(f'AI 修改建议生成失败: {e}')
        return error(f'AI分析失败: {friendly_ai_error(e)}')


@chapter_bp.route('/<int:chapter_id>/apply-suggestions', methods=['POST'])
def apply_suggestions(chapter_id):
    """根据 AI 修改建议批量重写全文"""
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    suggestions = data.get('suggestions') or []
    use_remote = data.get('use_remote', False)
    if not model:
        return error('必须指定模型名称')
    if not suggestions:
        return error('没有可应用的建议')

    chapter = Chapter.query.get(chapter_id)
    if not chapter or not chapter.content:
        return error('章节不存在或尚无正文')

    suggestion_lines = []
    for i, s in enumerate(suggestions[:10]):
        if isinstance(s, dict):
            stype = s.get('issue_type', '')
            loc = s.get('location', '')
            sug = s.get('suggestion', '')
        else:
            stype = loc = ''
            sug = str(s)
        suggestion_lines.append(f"【建议{i+1}】类型：{stype} 位置：{loc}\n修改要求：{sug}")

    combined = "\n\n".join(suggestion_lines)
    prompt = f"""请根据下面的修改建议，重写小说正文。

【原文完整内容】
{chapter.content}

【修改建议】
{combined}

【要求】
1. 必须应用以上所有修改建议，不要遗漏。
2. 保持原文的核心情节、人物、世界观不变，只针对建议指出的问题进行优化。
3. 修复后的文字必须自然融入上下文，语气、节奏与原文一致。
4. 直接输出修改后的完整正文，不需要解释或前后缀。"""

    try:
        result = call_ollama(
            prompt=prompt, model=model, temperature=0, max_retries=2,
            timeout=400, use_remote=use_remote, json_mode=False,
            remote_max_tokens=4000,
        )
        new_content = result.strip() if isinstance(result, str) else str(result).strip()
        if len(chapter.content) >= 400 and len(new_content) < len(chapter.content) * 0.5:
            from services.consistency_checker import _splice_partial
            new_content = _splice_partial(chapter.content, new_content) or new_content
        if len(new_content) < min(200, len(chapter.content)) or len(new_content) > len(chapter.content) * 2:
            return error('AI 返回内容异常，修改已拒绝')
        return success({
            "new_content": new_content,
            "chapter_id": chapter_id,
            "applied_count": len(suggestion_lines)
        }, '建议修改已生成，请确认后保存')
    except AIServiceError as e:
        logger.error(f"应用修改建议失败: {e}")
        return error(f"AI 修改失败: {friendly_ai_error(e)}")
    except Exception as e:
        logger.error(f"应用修改建议异常: {e}")
        return error(f"应用建议失败: {friendly_ai_error(e)}")

# AI检查指定章节一致性
@chapter_bp.route('/<int:chapter_id>/check-consistency', methods=['POST'])
def consistency_check(chapter_id):
    """AI检查章节一致性（返回结构化 JSON）"""
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    use_remote = data.get('use_remote', False)
    if not model:
        return error('必须指定模型名称')

    try:
        issues = check_chapter_consistency(chapter_id, model, use_remote=use_remote)
        return success(issues, '检查完成')
    except ValueError as e:
        return error(str(e))


@chapter_bp.route('/<int:chapter_id>/fix-consistency', methods=['POST'])
def consistency_fix(chapter_id):
    """根据一致性检查结果中的某个问题，让 AI 定向修复。"""
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    issue_description = (data.get('issue_description') or '').strip()
    suggested_fix = (data.get('suggested_fix') or '').strip()
    original_text = (data.get('original_text') or '').strip()
    if not model:
        return error('必须指定模型名称')
    if not issue_description:
        return error('必须提供问题描述')

    try:
        result = apply_consistency_fix(
            chapter_id, issue_description, suggested_fix or issue_description,
            model, use_remote=data.get('use_remote', False), original_text=original_text
        )
        return success(result, '定向修复已生成，请确认后保存')
    except ValueError as e:
        return error(str(e))


@chapter_bp.route('/<int:chapter_id>/fix-all-consistency', methods=['POST'])
def consistency_fix_all(chapter_id):
    """批量修复：把所有 issue 拼成一个列表一次给 AI，让 AI 逐项修改。"""
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    issues = data.get('issues') or []
    use_remote = data.get('use_remote', False)
    if not model:
        return error('必须指定模型名称')
    if not issues:
        return error('没有需要修复的问题')

    chapter = Chapter.query.get(chapter_id)
    if not chapter or not chapter.content:
        return error('章节不存在或尚无正文')

    combined = "\n\n".join(
        f"【问题{i+1}】\n描述：{(it.get('description') or '').strip()}\n建议：{(it.get('suggested_fix') or '').strip()}"
        for i, it in enumerate(issues[:8])
    )

    from services.skill_service import get_section
    batch_prompt = get_section('consistency.fix').format(
        full_content=chapter.content,
        issue_description='以下多个问题需同时修复：\n' + combined,
        suggested_fix='逐项按照建议修改，不要遗漏。',
    )

    try:
        result = call_ollama(
            prompt=batch_prompt, model=model, temperature=0, max_retries=2,
            timeout=600, use_remote=use_remote, json_mode=False,
            remote_max_tokens=4000,
        )
        new_content = result.strip() if isinstance(result, str) else str(result).strip()
        if len(new_content) < len(chapter.content) * 0.7:
            from services.consistency_checker import _splice_partial
            spliced = _splice_partial(chapter.content, new_content)
            if spliced:
                new_content = spliced
            else:
                return error('AI 只返回了局部片段且无法定位回原文，修复已拒绝，请重试')
        if len(new_content) > len(chapter.content) * 2:
            return error('AI 返回内容异常，修复已拒绝')
        return success({"new_content": new_content, "chapter_id": chapter_id, "fixed_count": len(issues[:8])}, '批量修复已生成，请确认后保存')
    except Exception as e:
        logger.error(f"批量一致性修复失败: {e}")
        return error(f"批量修复失败: {friendly_ai_error(e)}")

# 获取指定小说重大事件列表（分页）
@chapter_bp.route('/novels/<int:novel_id>/major-events', methods=['GET'])
def list_major_events(novel_id):
    """获取重大事件列表"""
    try:
        page = max(1, int(request.args.get('page', 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = int(request.args.get('per_page', 20))
    except (TypeError, ValueError):
        per_page = 20
    per_page = max(1, min(per_page, 100))

    keyword = (request.args.get('keyword') or '').strip()
    query = MajorEvent.query.filter_by(novel_id=novel_id)
    if keyword:
        like = f'%{keyword}%'
        query = query.filter(or_(MajorEvent.title.like(like), MajorEvent.description.like(like)))

    total = query.count()
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, total_pages)
    events = query.order_by(MajorEvent.chapter_number.desc(), MajorEvent.id)\
        .offset((page - 1) * per_page).limit(per_page).all()

    return success({
        'items': [{
            'id': e.id,
            'chapter_id': e.chapter_id,
            'chapter_number': e.chapter_number,
            'event_type': e.event_type,
            'title': e.title,
            'description': e.description,
            'significance': e.significance
        } for e in events],
        'total': total,
        'page': page,
        'per_page': per_page,
        'total_pages': total_pages
    })


# 获取小说目录（卷->章节树）
@chapter_bp.route('/novels/<int:novel_id>/toc', methods=['GET'])
def get_table_of_contents(novel_id):
    """获取小说目录（卷->章节树）"""
    novel = Novel.query.get(novel_id)
    if not novel:
        return error('小说不存在')

    volumes = Volume.query.filter_by(novel_id=novel_id).order_by(Volume.volume_number).all()
    chapters = (
        Chapter.query.join(Volume, Volume.id == Chapter.volume_id)
        .filter(Volume.novel_id == novel_id)
        .order_by(Volume.volume_number, Chapter.chapter_number).all()
    )
    grouped = {}
    for ch in chapters:
        grouped.setdefault(ch.volume_id, []).append(ch)

    toc = []
    for vol in volumes:
        toc.append({
            'volume_id': vol.id,
            'volume_number': vol.volume_number,
            'title': vol.title or f'第{vol.volume_number}卷',
            'chapters': [{
                'chapter_id': ch.id,
                'chapter_number': ch.chapter_number,
                'title': ch.title or f'第{ch.chapter_number}章',
                'status': ch.status
            } for ch in grouped.get(vol.id, [])]
        })
    return success(toc)


# 全书搜索：标题 / 章纲 / 正文
@chapter_bp.route('/novels/<int:novel_id>/search', methods=['GET'])
def search_chapters(novel_id):
    novel = Novel.query.get(novel_id)
    if not novel:
        return error('小说不存在')

    keyword = (request.args.get('keyword') or '').strip()
    if not keyword:
        return success([])
    try:
        limit = min(int(request.args.get('limit', 30)), 100)
    except (TypeError, ValueError):
        limit = 30

    like = f'%{keyword}%'
    chapters = (
        Chapter.query.join(Volume, Volume.id == Chapter.volume_id)
        .filter(Volume.novel_id == novel_id)
        .filter(or_(
            Chapter.title.like(like),
            Chapter.outline.like(like),
            Chapter.content.like(like),
        ))
        .order_by(Volume.volume_number, Chapter.chapter_number)
        .limit(limit)
        .all()
    )

    results = []
    for ch in chapters:
        content = ch.content or ''
        pos = content.find(keyword)
        if pos >= 0:
            start = max(0, pos - 40)
            end = min(len(content), pos + len(keyword) + 60)
            snippet = content[start:end].replace('\n', ' ')
            if start > 0:
                snippet = '…' + snippet
            if end < len(content):
                snippet += '…'
        else:
            snippet = (ch.outline or ch.title or '').replace('\n', ' ')[:100]

        results.append({
            'chapter_id': ch.id,
            'chapter_number': ch.chapter_number,
            'title': ch.title or f'第{ch.chapter_number}章',
            'volume_title': ch.volume.title if ch.volume else '',
            'status': ch.status,
            'snippet': snippet,
            'matched_in': 'content' if pos >= 0 else ('outline' if ch.outline else 'title'),
        })
    return success(results)


# 通过章节ID阅读（唯一 GET 处理器，同时返回编辑器所需字段）
@chapter_bp.route('/<int:chapter_id>', methods=['GET'])
def read_chapter(chapter_id):
    """阅读单章（返回正文、编辑器字段及上下章导航）"""
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    return success(_chapter_full_dict(chapter))


# 通过卷ID和章节号阅读
@chapter_bp.route('/volumes/<int:volume_id>/chapters/<int:chapter_number>', methods=['GET'])
def read_chapter_by_number(volume_id, chapter_number):
    """通过卷ID和章节号阅读"""
    chapter = Chapter.query.filter_by(volume_id=volume_id, chapter_number=chapter_number).first()
    if not chapter:
        return error('章节不存在')
    return success(_chapter_full_dict(chapter))


# 分页阅读（按段落数分页）
@chapter_bp.route('/<int:chapter_id>/paginated', methods=['GET'])
def read_chapter_paginated(chapter_id):
    """分页阅读（按段落数分页）"""
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')

    page = request.args.get('page', type=int)
    per_page = request.args.get('per_page', type=int)
    page = 1 if page is None else page
    per_page = 20 if per_page is None else per_page
    if per_page <= 0:
        return error('per_page 必须为正整数')
    if page <= 0:
        page = 1

    if not chapter.content:
        return success({
            'content': '',
            'total_paragraphs': 0,
            'page': 1,
            'total_pages': 1,
            'has_prev': False,
            'has_next': False,
            'prev_chapter_id': None,
            'next_chapter_id': None
        })

    paragraphs = chapter.content.split('\n\n')
    total_paragraphs = len(paragraphs)
    total_pages = max(1, (total_paragraphs + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))

    start = (page - 1) * per_page
    end = start + per_page
    content_page = '\n\n'.join(paragraphs[start:end])

    prev_chapter, next_chapter = _neighbor_chapters(chapter)
    return success({
        'content': content_page,
        'total_paragraphs': total_paragraphs,
        'page': page,
        'total_pages': total_pages,
        'has_prev': page > 1,
        'has_next': page < total_pages,
        'prev_chapter_id': prev_chapter.id if prev_chapter else None,
        'next_chapter_id': next_chapter.id if next_chapter else None
    })

# 获取指定小说阅读进度
@chapter_bp.route('/novels/<int:novel_id>/reading-progress', methods=['GET'])
def get_reading_progress(novel_id):
    progress = ReadingProgress.query.filter_by(novel_id=novel_id).first()
    if not progress:
        return success({'chapter_id': None, 'paragraph_position': 0})
    return success({
        'chapter_id': progress.chapter_id,
        'paragraph_position': progress.paragraph_position
    })

# 更新指定小说阅读进度
@chapter_bp.route('/novels/<int:novel_id>/reading-progress', methods=['PUT'])
def update_reading_progress(novel_id):
    data = request.get_json(silent=True) or {}
    chapter_id = data.get('chapter_id')
    position = data.get('paragraph_position', 0)
    if not isinstance(chapter_id, int) or not isinstance(position, int):
        return error('chapter_id 与 paragraph_position 必须为整数')
    if position < 0:
        return error('paragraph_position 不能为负数')

    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    if chapter.volume.novel_id != novel_id:
        return error('章节不属于该小说')

    progress = ReadingProgress.query.filter_by(novel_id=novel_id).first()
    if not progress:
        progress = ReadingProgress(
            novel_id=novel_id, chapter_id=chapter_id, paragraph_position=position)
        db.session.add(progress)
    else:
        progress.chapter_id = chapter_id
        progress.paragraph_position = position
    db.session.commit()
    return success(None, '进度已保存')


# 创建指定卷新章节
@chapter_bp.route('/volumes/<int:volume_id>/chapters', methods=['POST'])
def create_chapter(volume_id):
    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')
    if volume.novel and (volume.novel.writing_mode or 'long') == 'short':
        return error('短篇作品仅保留一篇正文，不可新增章节')
    data = request.get_json(silent=True) or {}
    max_ch = db.session.query(func.max(Chapter.chapter_number))\
        .filter(Chapter.volume_id == volume_id).scalar() or 0
    chapter = Chapter(
        volume_id=volume_id,
        chapter_number=max_ch + 1,
        title=data.get('title') or f'第{max_ch+1}章',
        outline=data.get('outline', '') or '',
        content=data.get('content', '') or '',
        status='draft'
    )
    db.session.add(chapter)
    db.session.commit()
    return success({'id': chapter.id, 'chapter_number': chapter.chapter_number}, '创建成功')

# 获取指定卷章节（分页）
@chapter_bp.route('/volumes/<int:volume_id>/chapters', methods=['GET'])
def list_chapters(volume_id):
    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')

    try:
        page = max(1, int(request.args.get('page', 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = int(request.args.get('per_page', 50))
    except (TypeError, ValueError):
        per_page = 50
    per_page = max(1, min(per_page, 200))

    keyword = (request.args.get('keyword') or '').strip()
    query = Chapter.query.filter_by(volume_id=volume_id)
    if keyword:
        conds = [Chapter.title.like(f'%{keyword}%')]
        if keyword.isdigit():
            conds.append(Chapter.chapter_number == int(keyword))
        query = query.filter(or_(*conds))

    total = query.count()
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, total_pages)
    chapters = query.order_by(Chapter.chapter_number)\
        .offset((page - 1) * per_page).limit(per_page).all()

    next_number = (db.session.query(func.max(Chapter.chapter_number))
                   .filter(Chapter.volume_id == volume_id).scalar() or 0) + 1

    return success({
        'items': [{
            'id': ch.id,
            'chapter_number': ch.chapter_number,
            'title': ch.title,
            'status': ch.status,
            'word_count': len(ch.content) if ch.content else 0
        } for ch in chapters],
        'total': total,
        'page': page,
        'per_page': per_page,
        'total_pages': total_pages,
        'next_chapter_number': next_number
    })

# 更新指定章节
@chapter_bp.route('/<int:chapter_id>', methods=['PUT'])
def update_chapter(chapter_id):
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    data = request.get_json(silent=True) or {}
    if 'title' in data:
        chapter.title = data['title'] or ''
    if 'outline' in data:
        chapter.outline = data['outline'] or ''
    if 'content' in data:
        new_content = data['content'] or ''
        if new_content != (chapter.content or ''):
            if chapter.volume and chapter.volume.novel and \
                    (chapter.volume.novel.writing_mode or 'long') == 'short':
                save_version(chapter, operation='manual_edit')
            record_feedback(
                'manual_edit',
                novel_id=chapter.volume.novel_id if chapter.volume else None,
                chapter_id=chapter.id,
                input_text=(chapter.content or '')[:500],
                output_text=new_content[:500],
                word_count=len(new_content),
            )
        chapter.content = new_content
    if 'status' in data:
        chapter.status = data['status'] or 'draft'
    db.session.commit()
    return success(None, '更新成功')

# 调整指定卷章节章节顺序
@chapter_bp.route('/reorder', methods=['PUT'])
def reorder_chapters():
    """调整章节顺序：接收 {volume_id: int, order: [chapter_id1, chapter_id2, ...]}"""
    data = request.get_json(silent=True) or {}
    volume_id = data.get('volume_id')
    order = data.get('order') or []
    if not volume_id or not order:
        return error('缺少参数')
    if len(set(order)) != len(order):
        return error('章节 ID 不能重复')

    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')
    if volume.novel and (volume.novel.writing_mode or 'long') == 'short':
        return error('短篇作品无需调整章节顺序')

    chapters = Chapter.query.filter_by(volume_id=volume_id).all()
    chapter_map = {c.id: c for c in chapters}
    if set(order) != set(chapter_map.keys()):
        return error('order 必须包含该卷全部章节且不能包含其他章节')

    try:
        # 两阶段：先临时负号，避免唯一约束在中间状态冲突
        for ch_id in order:
            chapter_map[ch_id].chapter_number = -(order.index(ch_id) + 1)
        db.session.flush()
        for idx, ch_id in enumerate(order, start=1):
            chapter_map[ch_id].chapter_number = idx
        db.session.commit()
    except Exception:
        db.session.rollback()
        return error('重新排序失败，请刷新目录后重试')
    return success(None, '顺序已更新')

# 获取指定章节章纲
@chapter_bp.route('/<int:chapter_id>/outline', methods=['GET'])
def get_chapter_outline(chapter_id):
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    return success({'outline': chapter.outline or ''})

# 更新指定章节章纲
@chapter_bp.route('/<int:chapter_id>/outline', methods=['PUT'])
def save_chapter_outline(chapter_id):
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    if chapter.volume and chapter.volume.novel and \
            (chapter.volume.novel.writing_mode or 'long') == 'short':
        return error('短篇请在作品设置中编辑完整大纲')
    data = request.get_json(silent=True) or {}
    chapter.outline = data.get('outline', '') or ''
    db.session.commit()
    return success(None, '章纲已保存')


# ---------- AI 味检测 / 一键去味 ----------
@chapter_bp.route('/<int:chapter_id>/ai-flavor', methods=['GET'])
def ai_flavor_check(chapter_id):
    """规则化检测正文 AI 味，返回评分、命中项与结构问题（不调用模型）。"""
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    return success(check_ai_flavor(chapter.content or ''))


@chapter_bp.route('/<int:chapter_id>/ai-flavor/analyze', methods=['POST'])
def ai_flavor_analyze(chapter_id):
    """模型辅助诊断：找出最像 AI 写的句子，给出原因和改写示范。"""
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    if not model:
        return error('必须指定模型名称')
    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    try:
        result = analyze_ai_flavor(chapter, model, use_remote=data.get('use_remote', False))
        return success(result, 'AI 深度分析完成')
    except ValueError as e:
        return error(str(e))
    except AIServiceError as e:
        logger.warning(f'AI 味深度分析失败: {e}')
        return error(f'AI 深度分析失败: {friendly_ai_error(e)}')


@chapter_bp.route('/<int:chapter_id>/ai-flavor/fix', methods=['POST'])
def ai_flavor_fix(chapter_id):
    """一键去 AI 味：段落级定点重写并直接保存（保存前写入版本历史）。"""
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    if not model:
        return error('必须指定模型名称')

    chapter = Chapter.query.get(chapter_id)
    if not chapter:
        return error('章节不存在')
    if len((chapter.content or '').strip()) < 120:
        return error('正文太短，无法检测 AI 味')

    acquired, _lock = try_chapter_lock(chapter_id, timeout=3)
    if not acquired:
        return error('本章正在生成中，请稍后再试')

    try:
        save_version(chapter, operation='ai_flavor_fix')
        result = fix_ai_flavor(chapter, model, use_remote=data.get('use_remote', False))
        if not result['changed']:
            return success(result, '没有可自动改写的句子，正文保持不变')

        chapter.content = result['content']
        db.session.commit()

        novel = chapter.volume.novel if chapter.volume else None
        record_feedback(
            'rewrite',
            novel_id=novel.id if novel else None,
            chapter_id=chapter.id,
            section_key='content.style_rewrite',
            input_text='一键去AI味',
            output_text=result['content'],
            word_count=len(result['content']),
            duration_ms=0,
        )
        return success(
            result,
            f"已改写 {result['rewritten']} 段，AI 味评分 {result['before']['score']} → {result['after']['score']}"
        )
    except AIServiceError as e:
        logger.warning(f'一键去 AI 味失败: {e}')
        return error(friendly_ai_error(e))
    finally:
        release_chapter_lock(chapter_id)