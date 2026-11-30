import difflib
import json
import re
from datetime import datetime

from flask import request
from loguru import logger

from config import db
from models.novel import SkillVersion, SkillFeedbackLog
from services import skill_service
from utils.response import success, error, PARAM_ERROR, NOT_FOUND
from . import skill_bp

SECTION_LABELS = skill_service.SECTION_LABELS
FEEDBACK_LABELS = skill_service.FEEDBACK_LABELS
FEEDBACK_ACTIONS = ['generate', 'rewrite', 'rollback', 'adopt', 'delete', 'manual_edit']


def _load_sections(raw):
    try:
        data = json.loads(raw or '{}')
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


def _public_sections(sections):
    """过滤内部标记字段（如 __defaults_version__），只返回可展示/编辑的提示词片段"""
    return {k: v for k, v in (sections or {}).items() if not k.startswith('__')}


def _version_brief(v):
    sections = _public_sections(_load_sections(v.sections))
    active = v.status == 'active'
    return {
        'id': v.id,
        'name': v.name,
        'description': v.description or '',
        'status': v.status,
        'is_default': bool(v.is_default),
        'parent_version_id': v.parent_version_id,
        'section_count': len(sections),
        'is_current': active,
        'created_at': v.created_at.strftime('%Y-%m-%d %H:%M:%S') if v.created_at else '',
        'activated_at': v.activated_at.strftime('%Y-%m-%d %H:%M:%S') if v.activated_at else '',
    }


def _parse_sections_body(data):
    """从请求体中取 sections；允许 dict，或 'sections_json' 字符串"""
    sections = data.get('sections')
    if sections is None and data.get('sections_json'):
        try:
            sections = json.loads(data['sections_json'])
        except (TypeError, ValueError):
            sections = None
    if sections is None:
        return None
    if not isinstance(sections, dict):
        raise ValueError('sections 必须是对象')
    filtered = {k: str(v or '') for k, v in sections.items() if k in SECTION_LABELS}
    if not filtered:
        raise ValueError('sections 中没有可识别的 section key')
    return filtered


# ---------------- 版本管理 ----------------

@skill_bp.route('', methods=['GET'])
def list_skills():
    """列出所有 Skill 版本"""
    versions = SkillVersion.query.order_by(SkillVersion.id.desc()).all()
    return success([_version_brief(v) for v in versions])


@skill_bp.route('/<int:version_id>', methods=['GET'])
def get_skill(version_id):
    """版本详情：完整 sections + 版本元信息"""
    v = SkillVersion.query.get(version_id)
    if not v:
        return error('Skill 版本不存在', NOT_FOUND), NOT_FOUND
    data = _version_brief(v)
    data['sections'] = _public_sections(_load_sections(v.sections))
    return success(data)


@skill_bp.route('', methods=['POST'])
def create_skill():
    """新建版本：基于某版本复制（base_version_id），或空白新建；sections 可选覆盖"""
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    if not name:
        return error('缺少版本名称', PARAM_ERROR), PARAM_ERROR

    base_id = data.get('base_version_id')
    sections = {}
    if base_id is not None:
        base = SkillVersion.query.get(base_id)
        if not base:
            return error('基础版本不存在', NOT_FOUND), NOT_FOUND
        sections = _load_sections(base.sections)
    else:
        # 未指定基础版本时，默认复制当前激活版本，便于"复制后修改"
        active = SkillVersion.query.filter_by(status='active').first()
        if active:
            sections = _load_sections(active.sections)

    try:
        override = _parse_sections_body(data)
    except ValueError as e:
        return error(str(e), PARAM_ERROR), PARAM_ERROR
    if override:
        sections.update(override)

    v = SkillVersion(
        name=name,
        description=data.get('description') or '',
        status='draft',
        is_default=False,
        parent_version_id=base_id,
        sections=json.dumps(sections, ensure_ascii=False),
    )
    db.session.add(v)
    db.session.commit()
    return success(_version_brief(v), '版本已创建')


@skill_bp.route('/<int:version_id>', methods=['PUT'])
def update_skill(version_id):
    """编辑 draft 版本；active/archived 不可直接编辑"""
    v = SkillVersion.query.get(version_id)
    if not v:
        return error('Skill 版本不存在', NOT_FOUND), NOT_FOUND
    if v.status != 'draft':
        return error('仅草稿版本可编辑，请先复制当前激活版本再修改', PARAM_ERROR), PARAM_ERROR

    data = request.get_json(silent=True) or {}
    if data.get('name'):
        v.name = data['name'].strip()
    if 'description' in data:
        v.description = data.get('description') or ''
    try:
        override = _parse_sections_body(data)
    except ValueError as e:
        return error(str(e), PARAM_ERROR), PARAM_ERROR
    if override is not None:
        sections = _load_sections(v.sections)
        sections.update(override)
        v.sections = json.dumps(sections, ensure_ascii=False)

    db.session.commit()
    return success(_version_brief(v), '版本已保存')


@skill_bp.route('/<int:version_id>/activate', methods=['POST'])
def activate_skill(version_id):
    """激活版本：原 active 降为 archived，并刷新运行时缓存"""
    v = SkillVersion.query.get(version_id)
    if not v:
        return error('Skill 版本不存在', NOT_FOUND), NOT_FOUND

    SkillVersion.query.filter_by(status='active').update(
        {'status': 'archived'}, synchronize_session=False)
    v.status = 'active'
    v.activated_at = datetime.utcnow()
    db.session.commit()
    skill_service.refresh_cache()
    logger.info(f'Skill 版本已切换: id={v.id}, name={v.name}')
    return success(_version_brief(v), '已激活该版本')


@skill_bp.route('/<int:version_id>', methods=['DELETE'])
def delete_skill(version_id):
    """删除版本：active 与 is_default 不可删除"""
    v = SkillVersion.query.get(version_id)
    if not v:
        return error('Skill 版本不存在', NOT_FOUND), NOT_FOUND
    if v.status == 'active':
        return error('激活中的版本不可删除，请先切换到其他版本', PARAM_ERROR), PARAM_ERROR
    if v.is_default:
        return error('默认初始版本不可删除', PARAM_ERROR), PARAM_ERROR
    db.session.delete(v)
    db.session.commit()
    return success({'id': version_id}, '删除成功')


@skill_bp.route('/<int:version_id>/diff', methods=['GET'])
def diff_skill(version_id):
    """与另一版本对比：逐 section 返回 unified diff"""
    v = SkillVersion.query.get(version_id)
    if not v:
        return error('Skill 版本不存在', NOT_FOUND), NOT_FOUND
    other_id = request.args.get('with', type=int)
    if other_id is None:
        return error('缺少 with 参数', PARAM_ERROR), PARAM_ERROR
    other = SkillVersion.query.get(other_id)
    if not other:
        return error('对比版本不存在', NOT_FOUND), NOT_FOUND

    a = _public_sections(_load_sections(v.sections))
    b = _public_sections(_load_sections(other.sections))
    diffs = []
    for key in sorted(set(a) | set(b)):
        left = (a.get(key) or '').splitlines()
        right = (b.get(key) or '').splitlines()
        if left == right:
            continue
        text = '\n'.join(difflib.unified_diff(
            left, right,
            fromfile=f'{v.id}:{key}', tofile=f'{other.id}:{key}',
            lineterm=''
        ))
        diffs.append({'key': key, 'label': SECTION_LABELS.get(key, key), 'diff': text})

    return success({'base_id': v.id, 'compare_id': other.id, 'diffs': diffs, 'has_diff': bool(diffs)})


# ---------------- 导入导出 ----------------

_SECTION_BLOCK = re.compile(
    r'<!-- skill-section-start:([\w.\-]+) -->\r?\n(.*?)\r?\n<!-- skill-section-end:\1 -->',
    re.S
)


@skill_bp.route('/<int:version_id>/export', methods=['GET'])
def export_skill(version_id):
    """导出为 markdown（保留 section 边界，可无损再导入）"""
    v = SkillVersion.query.get(version_id)
    if not v:
        return error('Skill 版本不存在', NOT_FOUND), NOT_FOUND

    sections = _public_sections(_load_sections(v.sections))
    lines = [f'# Skill 版本：{v.name}', '', v.description or '', '']
    for key in sorted(sections):
        lines.append(f'## {key}（{SECTION_LABELS.get(key, key)}）')
        lines.append(f'<!-- skill-section-start:{key} -->')
        lines.append(sections[key])
        lines.append(f'<!-- skill-section-end:{key} -->')
        lines.append('')
    markdown = '\n'.join(lines)
    return success({
        'filename': f'skill-{v.id}-{v.name}.md',
        'markdown': markdown,
    })


@skill_bp.route('/import', methods=['POST'])
def import_skill():
    """从 markdown 导入为新草稿版本"""
    data = request.get_json(silent=True) or {}
    markdown = data.get('markdown') or ''
    if not markdown.strip():
        return error('markdown 内容为空', PARAM_ERROR), PARAM_ERROR

    sections = {k: body for k, body in _SECTION_BLOCK.findall(markdown)}
    if not sections:
        return error('未解析到任何 section 块', PARAM_ERROR), PARAM_ERROR

    name = (data.get('name') or '').strip()
    if not name:
        m = re.search(r'^#\s*Skill 版本：(.+)$', markdown, re.M)
        name = (m.group(1).strip() if m else '') or f'导入版本 {datetime.now():%Y%m%d%H%M%S}'

    v = SkillVersion(
        name=name,
        description=data.get('description') or '',
        status='draft',
        is_default=False,
        sections=json.dumps(sections, ensure_ascii=False),
    )
    db.session.add(v)
    db.session.commit()
    return success(_version_brief(v), f'已导入 {len(sections)} 个 section')


# ---------------- 反馈数据 ----------------

@skill_bp.route('/feedback', methods=['GET'])
def list_feedback():
    """反馈日志分页查询"""
    try:
        page = max(1, int(request.args.get('page', 1)))
        per_page = max(1, min(int(request.args.get('per_page', request.args.get('limit', 20))), 200))
    except (TypeError, ValueError):
        page, per_page = 1, 20

    query = SkillFeedbackLog.query
    version_id = request.args.get('skill_version_id', type=int)
    if version_id is not None:
        query = query.filter_by(skill_version_id=version_id)
    section_key = request.args.get('section_key')
    if section_key:
        query = query.filter_by(section_key=section_key)
    action = request.args.get('action')
    if action:
        query = query.filter_by(action=action)

    total = query.count()
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, total_pages)
    logs = query.order_by(SkillFeedbackLog.id.desc())\
        .offset((page - 1) * per_page).limit(per_page).all()

    return success({
        'items': [{
            'id': log.id,
            'novel_id': log.novel_id,
            'chapter_id': log.chapter_id,
            'skill_version_id': log.skill_version_id,
            'section_key': log.section_key,
            'action': log.action,
            'input_excerpt': log.input_excerpt or '',
            'output_excerpt': log.output_excerpt or '',
            'word_count': log.word_count or 0,
            'duration_ms': log.duration_ms or 0,
            'self_check_warnings': log.self_check_warnings or '[]',
            'feedback_label': log.feedback_label,
            'created_at': log.created_at.strftime('%Y-%m-%d %H:%M:%S') if log.created_at else '',
        } for log in logs],
        'total': total,
        'page': page,
        'per_page': per_page,
        'total_pages': total_pages,
    })


@skill_bp.route('/feedback/stats', methods=['GET'])
def feedback_stats():
    """按版本聚合：生成次数、重写率、回滚/删除次数、告警数"""
    logs = SkillFeedbackLog.query.all()
    buckets = {}

    def bucket(version_id):
        if version_id not in buckets:
            buckets[version_id] = {
                'skill_version_id': version_id,
                'name': '',
                'generate': 0,
                'rewrite': 0,
                'rollback': 0,
                'delete': 0,
                'adopt': 0,
                'manual_edit': 0,
                'warning_count': 0,
                'total': 0,
                'rewrite_rate': 0.0,
            }
        return buckets[version_id]

    for log in logs:
        b = bucket(log.skill_version_id)
        b['total'] += 1
        if log.action in b:
            b[log.action] += 1
        try:
            parsed = json.loads(log.self_check_warnings or '[]')
            if parsed:
                b['warning_count'] += 1
        except (TypeError, ValueError):
            pass

    version_ids = [vid for vid in buckets if vid is not None]
    names = {v.id: v.name for v in SkillVersion.query.filter(SkillVersion.id.in_(version_ids)).all()} \
        if version_ids else {}
    for vid, b in buckets.items():
        b['name'] = names.get(vid, '未知/已删除版本' if vid else '未关联版本')
        b['rewrite_rate'] = round(b['rewrite'] / b['generate'], 4) if b['generate'] else 0.0

    stats = sorted(buckets.values(), key=lambda x: x['total'], reverse=True)
    return success({'items': stats, 'total_logs': len(logs)})


@skill_bp.route('/feedback/<int:log_id>', methods=['PUT'])
def update_feedback(log_id):
    """给反馈日志打标签"""
    log = SkillFeedbackLog.query.get(log_id)
    if not log:
        return error('反馈记录不存在', NOT_FOUND), NOT_FOUND
    data = request.get_json(silent=True) or {}
    label = data.get('feedback_label')
    if label is not None and label != '' and label not in FEEDBACK_LABELS:
        return error(f'不支持的标签，可选：{"/".join(FEEDBACK_LABELS)}', PARAM_ERROR), PARAM_ERROR
    log.feedback_label = label or None
    db.session.commit()
    return success({'id': log.id, 'feedback_label': log.feedback_label}, '标注已保存')


@skill_bp.route('/labels', methods=['GET'])
def feedback_labels():
    """返回 section 与反馈标签的元数据，供前端渲染"""
    return success({
        'sections': [{'key': k, 'label': v} for k, v in SECTION_LABELS.items()],
        'feedback_labels': FEEDBACK_LABELS,
        'actions': FEEDBACK_ACTIONS,
    })
