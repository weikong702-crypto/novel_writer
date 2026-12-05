from flask import request
from utils.response import success, error
from services.pipeline_service import start_volume_pipeline, pause_task, resume_task, cancel_task
from models import GenerationTask, Novel
from . import pipeline_bp
from loguru import logger


@pipeline_bp.route('/pipelines/start-volume', methods=['POST'])
def start_pipeline():
    """启动整卷生成流水线"""
    data = request.get_json(silent=True) or {}
    novel_id = data.get('novel_id')
    volume_number = data.get('volume_number', 1)
    model = data.get('model')
    auto_continue = bool(data.get('auto_continue', False))
    use_remote = bool(data.get('use_remote', False))

    if not novel_id or not model:
        return error('缺少 novel_id 或 model')
    if not isinstance(novel_id, int):
        return error('novel_id 必须为整数')
    if not isinstance(volume_number, int) or volume_number <= 0:
        return error('volume_number 必须为正整数')
    novel = Novel.query.get(novel_id)
    if novel and (novel.writing_mode or 'long') == 'short':
        return error('短篇作品无需整卷流水线，请在正文页分段生成')

    try:
        task_id = start_volume_pipeline(novel_id, volume_number, model,
                                        auto_continue, use_remote=use_remote)
        return success({'task_id': task_id}, '流水线已启动')
    except ValueError as e:
        return error(str(e))
    except Exception:
        logger.exception('启动流水线失败')
        return error('流水线启动失败，请稍后重试')


@pipeline_bp.route('/pipelines/<int:task_id>/pause', methods=['POST'])
def pause_pipeline(task_id):
    """暂停流水线"""
    try:
        pause_task(task_id)
        return success(None, '已暂停')
    except ValueError as e:
        return error(str(e))


@pipeline_bp.route('/pipelines/<int:task_id>/resume', methods=['POST'])
def resume_pipeline(task_id):
    """恢复流水线"""
    try:
        resume_task(task_id)
        return success(None, '已恢复')
    except ValueError as e:
        return error(str(e))


@pipeline_bp.route('/pipelines/<int:task_id>/cancel', methods=['POST'])
def cancel_pipeline(task_id):
    """取消流水线（不视为失败，已生成内容保留）"""
    try:
        cancel_task(task_id)
        return success(None, '已请求取消，当前步骤完成后将停止')
    except ValueError as e:
        return error(str(e))


@pipeline_bp.route('/pipelines/<int:task_id>', methods=['GET'])
def get_pipeline_status(task_id):
    """获取流水线状态"""
    task = GenerationTask.query.get(task_id)
    if not task:
        return error('任务不存在', 404)
    return success({
        'id': task.id,
        'novel_id': task.novel_id,
        'volume_id': task.volume_id,
        'task_type': task.task_type,
        'status': task.status,
        'current_step': task.current_step,
        'progress': task.progress,
        'model': task.model,
        'created_at': task.created_at.strftime('%Y-%m-%d %H:%M:%S') if task.created_at else '',
        'updated_at': task.updated_at.strftime('%Y-%m-%d %H:%M:%S') if task.updated_at else ''
    })