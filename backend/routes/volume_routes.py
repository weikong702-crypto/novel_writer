import json
from loguru import logger

from flask import request
from models import Volume, Novel, Chapter, Foreshadowing
from models.novel import (
    ChapterVersion, VolumeSummary, ChapterMemoryRef, CharacterStateSnapshot,
    MajorEvent, ReadingProgress,
)
from agents.volume_agent import generate_volume_outline, plan_volumes
from utils.helpers import call_ollama_api
from config import db
from services.ai_service import AIServiceError
from utils.response import success, error
from routes import volume_bp
from services.summary_compression import generate_volume_summary
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError



@volume_bp.route('/novels/<int:novel_id>/plan', methods=['POST'])
def plan_novel_volumes(novel_id):
    novel = Novel.query.get(novel_id)
    if novel and (novel.writing_mode or 'long') == 'short':
        return error('短篇作品无需分卷，请直接编辑完整短篇大纲')
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    if not model:
        return error('必须指定模型名称')
    try:
        raw = data.get('target_count')
        target_count = int(raw) if raw not in (None, '') else None
        result = plan_volumes(
            novel_id, target_count, model, use_remote=data.get('use_remote', False))
        return success({
            **result,
            'items': [v.to_dict() for v in result['items']],
        }, f"分卷规划完成，新建 {result['created_count']} 卷，请逐卷检查并确认")
    except (TypeError, ValueError) as e:
        db.session.rollback()
        return error(str(e) or '卷数格式不正确')
    except AIServiceError:
        db.session.rollback()
        return error('分卷规划失败，请检查模型服务后重试；已有卷不会受影响')
    except IntegrityError:
        db.session.rollback()
        return error('部分卷号已存在，请刷新卷列表后重试')


@volume_bp.route('/novels/<int:novel_id>/volumes/<int:volume_number>/generate-outline', methods=['POST'])
def generate_volume_outline_route(novel_id, volume_number):
    """为指定小说的指定卷生成卷大纲"""
    novel = Novel.query.get(novel_id)
    if novel and (novel.writing_mode or 'long') == 'short':
        return error('短篇作品无需生成卷大纲')
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    use_remote = data.get('use_remote', False)
    if not model:
        return error('必须指定模型名称')

    try:
        outline = generate_volume_outline(novel_id, volume_number, model, use_remote=use_remote)
        return success(outline, '卷大纲生成成功')
    except ValueError as e:
        return error(str(e))
    except AIServiceError:
        logger.exception('生成卷纲失败')
        return error('卷纲生成失败，请检查模型服务后重试；已有卷内容不受影响')
    except IntegrityError:
        db.session.rollback()
        return error(f'第{volume_number}卷已存在，请先确认卷列表')

@volume_bp.route('/<int:volume_id>/compress-summary', methods=['POST'])
def compress_volume_summary(volume_id):
    """手动触发卷摘要压缩"""
    volume = Volume.query.get(volume_id)
    if volume and volume.novel and (volume.novel.writing_mode or 'long') == 'short':
        return error('短篇作品无需生成卷摘要')
    data = request.get_json(silent=True) or {}
    model = data.get('model')
    use_remote = data.get('use_remote', False)
    if not model:
        return error('必须指定模型名称')
    try:
        generate_volume_summary(volume_id, model, use_remote=use_remote)
        return success(None, '卷摘要生成成功')
    except ValueError as e:
        return error(str(e))
    except AIServiceError as e:
        return error(f'卷摘要生成失败: {str(e)}')


@volume_bp.route('/novels/<int:novel_id>/volumes', methods=['POST'])
def create_volume(novel_id):
    novel = Novel.query.get(novel_id)
    if not novel:
        return error('小说不存在')
    if (novel.writing_mode or 'long') == 'short':
        return error('短篇作品仅保留一篇正文，不可新增卷')
    data = request.get_json(silent=True) or {}
    insert_at = data.get('insert_at')
    max_vol = db.session.query(func.max(Volume.volume_number))\
        .filter(Volume.novel_id == novel_id).scalar() or 0
    if insert_at is not None:
        try:
            insert_at = int(insert_at)
            if insert_at < 1:
                return error('insert_at 必须为正整数')
            if insert_at > max_vol + 1:
                return error(f'不能在第 {insert_at} 卷后插入（全书只有 {max_vol} 卷）')
        except (TypeError, ValueError):
            return error('insert_at 格式不正确')
        volumes_to_shift = Volume.query.filter(
            Volume.novel_id == novel_id,
            Volume.volume_number >= insert_at
        ).order_by(Volume.volume_number.desc()).all()
        for v in volumes_to_shift:
            v.volume_number += 1
        db.session.flush()
        new_number = insert_at
        shifted = len(volumes_to_shift)
    else:
        new_number = max_vol + 1
        shifted = 0
    volume = Volume(
        novel_id=novel_id,
        volume_number=new_number,
        title=data.get('title') or f'第{new_number}卷',
        summary=data.get('summary', data.get('outline', '')) or ''
    )
    db.session.add(volume)
    db.session.commit()
    extra = f'（后续 {shifted} 卷已自动后移）' if shifted else ''
    return success(
        {'id': volume.id, 'volume_number': volume.volume_number, 'shifted': shifted},
        f'创建成功{extra}'
    )

def _readable(value):
    """把 AI 生成的嵌套结构压成一行可读文本，避免前端直接显示 JSON"""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return '；'.join(f'{k}：{_readable(v)}' for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return '、'.join(_readable(item) for item in value if item not in (None, ''))
    return str(value)


def _structured_outline(volume):
    try:
        data = json.loads(volume.outline_data or '{}')
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


def _compressed_summary_data(vs):
    """把 VolumeSummary 的 JSON 字段转成前端可直接展示的结构"""
    if not vs:
        return {'compressed_summary': '', 'key_events': [], 'character_arcs': {},
                'summary_generated_at': ''}
    try:
        key_events = json.loads(vs.key_events or '[]')
    except (TypeError, ValueError):
        key_events = []
    try:
        character_arcs = json.loads(vs.character_arcs or '{}')
    except (TypeError, ValueError):
        character_arcs = {}
    return {
        'compressed_summary': vs.summary or '',
        'key_events': [_readable(e) for e in key_events] if isinstance(key_events, list) else [],
        'character_arcs': {str(k): _readable(v) for k, v in character_arcs.items()}
        if isinstance(character_arcs, dict) else {},
        'summary_generated_at': vs.generated_at.strftime('%Y-%m-%d %H:%M') if vs.generated_at else ''
    }


@volume_bp.route('/<int:volume_id>', methods=['GET'])
def get_volume(volume_id):
    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')
    data = {
        'id': volume.id,
        'novel_id': volume.novel_id,
        'volume_number': volume.volume_number,
        'title': volume.title,
        'summary': volume.summary or '',
        'status': volume.status or 'draft',
        'planned_chapters': volume.planned_chapters or 0,
        'outline_data': _structured_outline(volume),
        'chapter_count': Chapter.query.filter_by(volume_id=volume.id).count()
    }
    data.update(_compressed_summary_data(
        VolumeSummary.query.filter_by(volume_id=volume.id).first()))
    return success(data)

@volume_bp.route('/novels/<int:novel_id>/volumes', methods=['GET'])
def list_volumes(novel_id):
    volumes = Volume.query.filter_by(novel_id=novel_id).order_by(Volume.volume_number).all()
    volume_ids = [v.id for v in volumes]
    chapter_counts = {}
    summary_map = {}
    if volume_ids:
        chapter_counts = dict(
            db.session.query(Chapter.volume_id, func.count(Chapter.id))
            .filter(Chapter.volume_id.in_(volume_ids))
            .group_by(Chapter.volume_id).all()
        )
        summary_map = {vs.volume_id: vs for vs in
                       VolumeSummary.query.filter(VolumeSummary.volume_id.in_(volume_ids)).all()}
    items = []
    for v in volumes:
        item = {
            'id': v.id,
            'volume_number': v.volume_number,
            'title': v.title,
            'summary': v.summary or '',
            'outline': v.summary or '',
            'status': v.status or 'draft',
            'planned_chapters': v.planned_chapters or 0,
            'outline_data': _structured_outline(v),
            'chapter_count': chapter_counts.get(v.id, 0)
        }
        item.update(_compressed_summary_data(summary_map.get(v.id)))
        items.append(item)
    return success(items)

@volume_bp.route('/<int:volume_id>', methods=['PUT'])
def update_volume(volume_id):
    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')
    if volume.novel and (volume.novel.writing_mode or 'long') == 'short':
        return error('短篇作品的内部正文容器不可编辑')
    data = request.get_json(silent=True) or {}
    content_changed = False
    if 'title' in data:
        volume.title = (data['title'] or '').strip() or f'第{volume.volume_number}卷'
    if 'summary' in data or 'outline' in data:
        new_summary = data.get('summary', data.get('outline', '')) or ''
        content_changed = content_changed or new_summary != (volume.summary or '')
        volume.summary = new_summary
    if 'planned_chapters' in data:
        try:
            planned_chapters = max(1, min(int(data['planned_chapters']), 200))
            content_changed = content_changed or planned_chapters != volume.planned_chapters
            volume.planned_chapters = planned_chapters
        except (TypeError, ValueError):
            return error('预计章数必须为 1-200 的整数')
    if 'outline_data' in data:
        if not isinstance(data['outline_data'], dict):
            return error('结构化卷纲格式错误')
        content_changed = content_changed or data['outline_data'] != _structured_outline(volume)
        volume.outline_data = json.dumps(data['outline_data'], ensure_ascii=False)
    if content_changed and volume.status in ('confirmed', 'chapters_ready'):
        volume.status = 'draft'
    db.session.commit()
    return success({'status': volume.status}, '卷纲已保存，请确认后再生成章纲')

@volume_bp.route('/<int:volume_id>/confirm', methods=['PUT'])
def confirm_volume(volume_id):
    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')
    if volume.novel and (volume.novel.writing_mode or 'long') == 'short':
        return error('短篇作品无需确认卷纲')
    if not (volume.summary or '').strip():
        return error('请先填写并保存卷纲')
    volume.status = 'confirmed'
    db.session.commit()
    return success({
        'id': volume.id, 'status': volume.status,
        'planned_chapters': volume.planned_chapters or 0,
    }, '卷纲已确认，可以生成本卷章纲')

@volume_bp.route('/<int:volume_id>', methods=['DELETE'])
def delete_volume(volume_id):
    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')
    if volume.novel and (volume.novel.writing_mode or 'long') == 'short':
        return error('短篇正文容器不可单独删除；如需删除，请删除整部作品')

    chapter_ids = [c.id for c in Chapter.query.filter_by(volume_id=volume_id).all()]
    if chapter_ids:
        ChapterVersion.query.filter(ChapterVersion.chapter_id.in_(chapter_ids)).delete(
            synchronize_session=False)
        Foreshadowing.query.filter(Foreshadowing.chapter_id.in_(chapter_ids)).delete(
            synchronize_session=False)
        MajorEvent.query.filter(MajorEvent.chapter_id.in_(chapter_ids)).delete(
            synchronize_session=False)
        CharacterStateSnapshot.query.filter(
            CharacterStateSnapshot.chapter_id.in_(chapter_ids)).delete(synchronize_session=False)
        ChapterMemoryRef.query.filter(ChapterMemoryRef.chapter_id.in_(chapter_ids)).delete(
            synchronize_session=False)
        ReadingProgress.query.filter(ReadingProgress.chapter_id.in_(chapter_ids)).delete(
            synchronize_session=False)
    VolumeSummary.query.filter_by(volume_id=volume_id).delete(synchronize_session=False)

    db.session.delete(volume)
    db.session.commit()
    return success(None, '删除成功')




@volume_bp.route('/<int:volume_id>/outline', methods=['GET'])
def get_volume_outline(volume_id):
    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')
    return success({'summary': volume.summary or ''})

@volume_bp.route('/<int:volume_id>/outline', methods=['PUT'])
def save_volume_outline(volume_id):
    volume = Volume.query.get(volume_id)
    if not volume:
        return error('卷不存在')
    if volume.novel and (volume.novel.writing_mode or 'long') == 'short':
        return error('短篇请在作品设置中编辑完整大纲')
    data = request.get_json(silent=True) or {}
    new_outline = data.get('outline', '') or ''
    if new_outline != (volume.summary or '') and volume.status in ('confirmed', 'chapters_ready'):
        volume.status = 'draft'
    volume.summary = new_outline
    db.session.commit()
    return success(None, '卷纲已保存，请确认后再生成章纲')