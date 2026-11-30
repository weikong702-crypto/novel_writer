"""
Skill 版本服务：写作规则/提示词的版本化加载与反馈采集。

设计原则：
- Skill 与小说设定库完全分离，只存写作规则，绝不触碰 Novel/Character 等业务数据。
- 运行时优先加载当前激活版本的 section；缺失或无激活版本时回退到代码内默认常量，
  保证迁移前后生成结果完全等价。
- 激活版本缓存到 current_app.extensions，每个 Flask app 独立，测试间不污染。
- 默认常量采用懒加载（函数内 import），避免与 agent 模块形成循环导入。
"""
import json
from datetime import datetime
from loguru import logger
from config import db
from models.novel import SkillVersion, SkillFeedbackLog

# section_key -> 人类可读名称（前端展示用）
SECTION_LABELS = {
    'content.anti_ai_rules': '正文-去AI味规则',
    'content.first_segment': '正文-首段生成',
    'content.continuation': '正文-续写',
    'content.fill_gap': '正文-补写',
    'content.style_rewrite': '正文-AI腔定点重写',
    'style.reference': '文风正例样本',
    'chapter.outline': '章纲生成',
    'chapter.batch_outline': '整卷-批量章纲规划',
    'chapter.output_constraint': '章纲-输出约束',
    'outline.main': '总纲生成',
    'short.outline': '短篇-完整大纲',
    'short.segment': '短篇-中间段正文',
    'short.segment_final': '短篇-结局段正文',
    'short.polish': '短篇-内容润色',
    'outline.output_constraint': '总纲-输出约束',
    'setting.polish': '世界观-调整润色',
    'outline.polish': '总纲-调整润色',
    'summary.chapter': '章节摘要生成',
    'summary.output_constraint': '摘要-输出约束',
    'volume.outline': '卷纲生成',
    'volume.plan': '总纲-批量分卷规划',
    'volume.output_constraint': '卷纲-输出约束',
    'foreshadow.extract': '伏笔提取',
    'modify.content': '正文改写',
    'compression.volume_summary': '卷摘要压缩',
    'compression.event_extract': '重大事件提取',
    'character.extract': '角色提取',
    'consistency.check': '一致性检查',
    'consistency.fix': '一致性定向修复',
}

FEEDBACK_LABELS = ['ooc', '节奏差', '伏笔遗忘', '套路化', '力量崩坏', '写得好', '逻辑矛盾']

# 代码内默认提示词的版本号：改动默认模板后 +1，
# 启动时会把「系统默认版本」的对应片段同步为最新，用户自建版本不受影响。
DEFAULT_SECTIONS_VERSION = 3

_DEFAULTS_MARKER_KEY = '__defaults_version__'

_default_sections_cache = None


def _default_sections():
    """懒加载全部默认提示词片段（函数内 import，避免循环导入）"""
    global _default_sections_cache
    if _default_sections_cache is not None:
        return _default_sections_cache
    from agents import (
        content_agent, chapter_agent, outline_agent, summary_agent,
        volume_agent, foreshadow_agent, modify_agent,
    )
    from services import summary_compression, character_tracker
    from agents import short_content_agent
    from services import consistency_checker

    mapping = {
        'content.anti_ai_rules': content_agent.ANTI_AI_RULES,
        'content.first_segment': content_agent.FIRST_SEGMENT_PROMPT,
        'content.continuation': content_agent.CONTINUATION_PROMPT,
        'content.fill_gap': content_agent.FILL_GAP_PROMPT,
        'content.style_rewrite': content_agent.STYLE_REWRITE_PROMPT,
        'style.reference': content_agent.STYLE_REFERENCE_DEFAULT,
        'chapter.outline': chapter_agent.GENERATE_CHAPTER_OUTLINE_PROMPT,
        'chapter.batch_outline': chapter_agent.BATCH_CHAPTER_OUTLINE_PROMPT,
        'chapter.output_constraint': chapter_agent.OUTPUT_CONSTRAINT,
        'outline.main': outline_agent.GENERATE_OUTLINE_PROMPT_TEMPLATE,
        'short.outline': outline_agent.SHORT_OUTLINE_PROMPT,
        'short.segment': short_content_agent.SHORT_SEGMENT_PROMPT,
        'short.segment_final': short_content_agent.SHORT_FINAL_SEGMENT_PROMPT,
        'short.polish': outline_agent.SHORT_POLISH_PROMPT,
        'outline.output_constraint': outline_agent.OUTPUT_CONSTRAINT,
        'setting.polish': outline_agent.SETTING_POLISH_PROMPT,
        'outline.polish': outline_agent.OUTLINE_POLISH_PROMPT,
        'summary.chapter': summary_agent.GENERATE_SUMMARY_PROMPT,
        'summary.output_constraint': summary_agent.OUTPUT_CONSTRAINT,
        'volume.outline': volume_agent.GENERATE_VOLUME_OUTLINE_PROMPT,
        'volume.plan': volume_agent.VOLUME_PLAN_PROMPT,
        'volume.output_constraint': volume_agent.OUTPUT_CONSTRAINT,
        'foreshadow.extract': foreshadow_agent.EXTRACT_PROMPT,
        'modify.content': modify_agent.MODIFY_PROMPT,
        'compression.volume_summary': summary_compression.VOLUME_SUMMARY_PROMPT,
        'compression.event_extract': summary_compression.EVENT_EXTRACT_PROMPT,
        'character.extract': character_tracker.EXTRACT_PROMPT,
        'consistency.check': consistency_checker.CONSISTENCY_PROMPT,
        'consistency.fix': consistency_checker.FIX_PROMPT,
    }
    _default_sections_cache = mapping
    return mapping


def _cache():
    """取当前 app 的 skill 缓存（每个 app 独立），无 app context 时返回 None"""
    try:
        from flask import current_app
        ext = current_app.extensions
        if 'skill_cache' not in ext:
            ext['skill_cache'] = {'version_id': None, 'sections': None}
        return ext['skill_cache']
    except RuntimeError:
        return None


def _load_sections(raw):
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return {}


def refresh_cache():
    """从数据库重新加载激活版本到缓存"""
    cache = _cache()
    v = SkillVersion.query.filter_by(status='active')\
        .order_by(SkillVersion.activated_at.desc(), SkillVersion.id.desc())\
        .first()
    if cache is None:
        return v
    if v:
        cache['version_id'] = v.id
        cache['sections'] = _load_sections(v.sections)
    else:
        cache['version_id'] = None
        cache['sections'] = {}
    return v


def get_active_version_id():
    cache = _cache()
    if cache is None or cache.get('sections') is None:
        refresh_cache()
        cache = _cache()
    return cache.get('version_id') if cache else None


def get_section(key):
    """获取指定 section 的提示词内容：优先激活版本，缺失回退默认常量"""
    cache = _cache()
    if cache is None or cache.get('sections') is None:
        refresh_cache()
        cache = _cache()
    sections = cache.get('sections') if cache else None
    if sections and key in sections and sections[key]:
        return sections[key]
    return _default_sections().get(key, '')


def get_default_sections():
    sections = dict(_default_sections())
    sections[_DEFAULTS_MARKER_KEY] = DEFAULT_SECTIONS_VERSION
    return sections


def get_active_sections():
    """返回当前激活版本的全部 sections（用于详情展示），无激活则返回默认"""
    cache = _cache()
    if cache is None or cache.get('sections') is None:
        refresh_cache()
        cache = _cache()
    if cache and cache.get('sections'):
        return {k: v for k, v in cache['sections'].items() if not k.startswith('__')}
    return {k: v for k, v in get_default_sections().items() if not k.startswith('__')}


def init_default_skill():
    """表为空时用代码内默认提示词生成初始 active 版本；

    已有「系统默认版本」时，按 DEFAULT_SECTIONS_VERSION 把代码内的最新默认模板同步进去，
    保证改了代码提示词后立刻生效；用户自建版本一律不动。
    """
    if SkillVersion.query.first() is None:
        version = SkillVersion(
            name='默认写作规则（初始版本）',
            description='系统首次启动时根据代码内默认提示词自动生成，可复制为新版本后编辑。',
            status='active',
            is_default=True,
            sections=json.dumps(get_default_sections(), ensure_ascii=False),
            activated_at=datetime.utcnow(),
        )
        db.session.add(version)
        db.session.commit()
        refresh_cache()
        logger.info(f'已初始化默认 Skill 版本: id={version.id}, sections={len(get_default_sections())}')
        return version

    default_version = SkillVersion.query.filter_by(is_default=True)\
        .order_by(SkillVersion.id.desc()).first()
    if default_version:
        current = _load_sections(default_version.sections)
        if current.get(_DEFAULTS_MARKER_KEY) != DEFAULT_SECTIONS_VERSION:
            merged = dict(current)
            merged.update(get_default_sections())
            default_version.sections = json.dumps(merged, ensure_ascii=False)
            db.session.commit()
            logger.info(
                f'系统默认 Skill 版本已同步到代码最新模板: id={default_version.id}, '
                f'version={DEFAULT_SECTIONS_VERSION}')
    refresh_cache()
    return None


# ---------------- 反馈采集 ----------------

def _excerpt(text, limit=500):
    text = (text or '').strip()
    return text if len(text) <= limit else text[:limit]


def record_feedback(action, *, novel_id=None, chapter_id=None, section_key=None,
                    input_text='', output_text='', word_count=0, duration_ms=0,
                    self_check_warnings=None, skill_version_id=None):
    """记录一条反馈日志；任何异常只记日志不中断主流程"""
    try:
        if skill_version_id is None:
            skill_version_id = get_active_version_id()
        log = SkillFeedbackLog(
            novel_id=novel_id,
            chapter_id=chapter_id,
            skill_version_id=skill_version_id,
            section_key=section_key,
            action=action,
            input_excerpt=_excerpt(input_text),
            output_excerpt=_excerpt(output_text),
            word_count=word_count or 0,
            duration_ms=duration_ms or 0,
            self_check_warnings=json.dumps(self_check_warnings or [], ensure_ascii=False),
        )
        db.session.add(log)
        db.session.commit()
        return log.id
    except Exception as e:
        logger.warning(f'记录 skill 反馈失败（已忽略）: {e}')
        db.session.rollback()
        return None