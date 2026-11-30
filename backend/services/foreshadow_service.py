import json
from datetime import datetime
from loguru import logger
from config import db
from models import Foreshadowing, Chapter, Novel, Volume
from sqlalchemy import func

def get_foreshadow_list(novel_id: int, page: int = 1, per_page: int = 20,
                         status: str = None, importance: str = None,
                         min_chapter: int = None, max_chapter: int = None):
    """获取伏笔列表，支持筛选和分页"""
    query = Foreshadowing.query.filter_by(novel_id=novel_id)

    if status:
        query = query.filter(Foreshadowing.status == status)
    if importance:
        query = query.filter(Foreshadowing.importance == importance)
    if min_chapter is not None:
        query = query.filter(Foreshadowing.buried_chapter_number >= min_chapter)
    if max_chapter is not None:
        query = query.filter(Foreshadowing.buried_chapter_number <= max_chapter)

    total = query.count()
    query = query.order_by(Foreshadowing.buried_chapter_number.desc(),
                           Foreshadowing.importance.desc())
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    items = []
    for f in pagination.items:
        items.append({
            'id': f.id,
            'chapter_id': f.chapter_id,
            'buried_chapter_number': f.buried_chapter_number,
            'description': f.description,
            'importance': f.importance,
            'status': f.status,
            'expected_resolve_chapter': f.expected_resolve_chapter,
            'resolved_chapter_number': f.resolved_chapter_number,
            'related_character_ids': json.loads(f.related_character_ids) if f.related_character_ids else [],
            'notes': f.notes,
            'created_at': f.created_at.strftime('%Y-%m-%d %H:%M:%S'),
            'resolved_at': f.resolved_at.strftime('%Y-%m-%d %H:%M:%S') if f.resolved_at else None
        })

    return {
        'items': items,
        'total': total,
        'page': page,
        'per_page': per_page,
        'pages': pagination.pages
    }


def get_foreshadow_stats(novel_id: int):
    """获取伏笔统计信息"""
    total = Foreshadowing.query.filter_by(novel_id=novel_id).count()
    if total == 0:
        return {
            'total': 0,
            'by_status': {},
            'by_importance': {},
            'unfilled_rate': 0,
            'critical_unfilled': 0
        }

    # 按状态统计
    status_counts = db.session.query(
        Foreshadowing.status, func.count(Foreshadowing.id)
    ).filter_by(novel_id=novel_id).group_by(Foreshadowing.status).all()
    by_status = {s: c for s, c in status_counts}

    # 按重要性统计
    importance_counts = db.session.query(
        Foreshadowing.importance, func.count(Foreshadowing.id)
    ).filter_by(novel_id=novel_id).group_by(Foreshadowing.importance).all()
    by_importance = {i: c for i, c in importance_counts}

    # 未填率（pending + abandoned）
    unfilled = by_status.get('pending', 0) + by_status.get('abandoned', 0)
    unfilled_rate = round(unfilled / total * 100, 1) if total > 0 else 0

    # 关键伏笔未填数量
    critical_unfilled = Foreshadowing.query.filter_by(
        novel_id=novel_id, importance='critical', status='pending'
    ).count()

    return {
        'total': total,
        'by_status': by_status,
        'by_importance': by_importance,
        'unfilled_rate': unfilled_rate,
        'critical_unfilled': critical_unfilled
    }


def mark_foreshadow_status(foreshadow_id: int, new_status: str,
                           resolved_chapter_number: int = None, notes: str = None):
    """标记伏笔状态（filled / abandoned）"""
    f = Foreshadowing.query.get(foreshadow_id)
    if not f:
        raise ValueError("伏笔不存在")
    if new_status not in ('filled', 'abandoned'):
        raise ValueError("状态只能为 filled 或 abandoned")

    f.status = new_status
    f.resolved_at = datetime.utcnow()
    if resolved_chapter_number is not None:
        f.resolved_chapter_number = resolved_chapter_number
    if notes is not None:
        f.notes = notes
    db.session.commit()
    return f


def get_overdue_reminders(novel_id: int, current_chapter_number: int = None):
    """
    获取待回收提醒列表：
    - 所有 pending 状态的伏笔
    - 按 overdue 程度排序（埋设章节越久远、重要性越高越靠前）
    - 如果提供了 current_chapter_number，计算距离
    """
    if current_chapter_number is None:
        # 获取该小说最新章节号（章号属于卷内编号，需经卷关联到小说）
        latest = Chapter.query.join(Volume, Chapter.volume_id == Volume.id)\
            .filter(Volume.novel_id == novel_id)\
            .order_by(Chapter.chapter_number.desc()).first()
        current_chapter_number = latest.chapter_number if latest else 9999

    pendings = Foreshadowing.query.filter_by(
        novel_id=novel_id, status='pending'
    ).all()

    reminders = []
    for f in pendings:
        distance = current_chapter_number - f.buried_chapter_number
        # 权重计算：距离越大、重要性越高越紧急
        importance_weight = {'critical': 3, 'normal': 2, 'minor': 1}
        urgency = distance * importance_weight.get(f.importance, 1)

        reminders.append({
            'id': f.id,
            'description': f.description,
            'importance': f.importance,
            'buried_chapter': f.buried_chapter_number,
            'distance': distance,
            'urgency_score': urgency,
            'expected_resolve_chapter': f.expected_resolve_chapter,
            'related_character_ids': json.loads(f.related_character_ids) if f.related_character_ids else []
        })

    # 按紧迫度降序排列
    reminders.sort(key=lambda x: x['urgency_score'], reverse=True)
    return reminders