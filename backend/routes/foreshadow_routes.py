from flask import request
from utils.response import success, error, PARAM_ERROR, NOT_FOUND
from models import Foreshadowing
from services.foreshadow_service import (
    get_foreshadow_list,
    get_foreshadow_stats,
    mark_foreshadow_status,
    get_overdue_reminders
)
from . import foreshadow_bp

@foreshadow_bp.route('/novels/<int:novel_id>/foreshadows', methods=['GET'])
def list_foreshadows(novel_id):
    """获取伏笔列表"""
    page = request.args.get('page', 1, type=int) or 1
    per_page = request.args.get('per_page', 20, type=int) or 20
    if per_page <= 0:
        return error('per_page 必须为正整数')
    status = request.args.get('status')
    importance = request.args.get('importance')
    min_chapter = request.args.get('min_chapter', type=int)
    max_chapter = request.args.get('max_chapter', type=int)

    data = get_foreshadow_list(
        novel_id, page=page, per_page=per_page,
        status=status, importance=importance,
        min_chapter=min_chapter, max_chapter=max_chapter
    )
    return success(data)

@foreshadow_bp.route('/novels/<int:novel_id>/foreshadows/stats', methods=['GET'])
def foreshadow_stats(novel_id):
    """伏笔统计"""
    stats = get_foreshadow_stats(novel_id)
    return success(stats)

@foreshadow_bp.route('/foreshadows/<int:foreshadow_id>', methods=['PUT'])
def update_foreshadow(foreshadow_id):
    """更新伏笔状态"""
    data = request.get_json(silent=True) or {}
    new_status = data.get('status')
    if not new_status:
        return error('缺少 status 字段')

    resolved_chapter = data.get('resolved_chapter_number')
    notes = data.get('notes')

    try:
        f = mark_foreshadow_status(foreshadow_id, new_status, resolved_chapter, notes)
        return success({
            'id': f.id,
            'status': f.status,
            'resolved_at': f.resolved_at.strftime('%Y-%m-%d %H:%M:%S') if f.resolved_at else None
        }, '更新成功')
    except ValueError as e:
        return error(str(e))

@foreshadow_bp.route('/novels/<int:novel_id>/foreshadows/reminders', methods=['GET'])
def foreshadow_reminders(novel_id):
    """获取伏笔回收提醒列表"""
    current_chapter = request.args.get('current_chapter', type=int)
    reminders = get_overdue_reminders(novel_id, current_chapter)
    return success(reminders)