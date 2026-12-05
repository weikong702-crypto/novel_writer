import threading
import time
from flask import current_app
from loguru import logger
from config import db
from models import Novel, Volume, Chapter, GenerationTask
from agents.volume_agent import generate_volume_outline
from agents.chapter_agent import generate_chapter_outline
from agents.content_agent import generate_content
from agents.summary_agent import generate_summary
from services.summary_compression import generate_volume_summary
from services.ai_service import friendly_ai_error
from utils.locks import _lock_mgr

_task_events = {}
_task_lock = threading.Lock()

# 任务是否走远程 API。流水线线程与任务同生命周期，进程重启后任务本就无法续跑，
# 因此用内存映射即可，不必新增数据库字段。
_task_remote = {}


def _chapter_cooldown():
    """每章之间停顿，让显卡温度和风扇转速回落（测试环境跳过）。"""
    if current_app.config.get('TESTING'):
        return
    seconds = current_app.config.get('AI_CHAPTER_COOLDOWN', 20)
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        seconds = 0
    if seconds > 0:
        logger.info(f'散热停顿 {seconds:.0f}s 后继续下一章')
        time.sleep(seconds)


def _check_novel_not_busy(novel_id: int):
    """启动 Pipeline 前检查该小说是否已有任务在跑或被锁定。

    之前失败/中断留下的 paused 任务不应阻塞新任务，直接标记为已取消；
    只有正在运行或排队中的任务才需要用户先处理。
    """
    running = GenerationTask.query.filter(
        GenerationTask.novel_id == novel_id,
        GenerationTask.status.in_(['pending', 'running']),
        GenerationTask.progress < 100,
    ).first()
    if running:
        raise ValueError(
            f"该小说已有一个任务 #{running.id} 正在{running.status}中，"
            f"请先暂停或等它完成后再启动新任务"
        )

    stale = GenerationTask.query.filter(
        GenerationTask.novel_id == novel_id,
        GenerationTask.status == 'paused',
    ).all()
    for item in stale:
        item.status = 'cancelled'
    if stale:
        db.session.commit()
        logger.info(f"已自动清理 {len(stale)} 个遗留的暂停任务")


def start_volume_pipeline(novel_id: int, volume_number: int, model: str,
                          auto_continue: bool = False, use_remote: bool = False) -> int:
    """启动整卷生成流水线，返回 task_id。"""
    novel = Novel.query.get(novel_id)
    if not novel:
        raise ValueError("小说不存在")

    _check_novel_not_busy(novel_id)

    task = GenerationTask(
        novel_id=novel_id,
        task_type='volume',
        status='running',
        current_step='outline',
        progress=0,
        model=model,
        volume_id=None,
    )
    db.session.add(task)
    db.session.commit()
    task_id = task.id

    app = current_app._get_current_object()

    event = threading.Event()
    cancel_flag = threading.Event()
    if auto_continue:
        event.set()
    with _task_lock:
        _task_events[task_id] = {'event': event, 'cancel': cancel_flag}
        _task_remote[task_id] = bool(use_remote)

    thread = threading.Thread(
        target=_run_pipeline,
        args=(app, task_id, volume_number, event, cancel_flag),
        daemon=True,
        name=f"pipeline-{task_id}",
    )
    thread.start()
    logger.info(f"Pipeline 任务 #{task_id} 已启动 (novel={novel_id}, volume={volume_number})")
    return task_id


def pause_task(task_id: int):
    task = GenerationTask.query.get(task_id)
    if not task:
        raise ValueError("任务不存在")
    if task.status not in ('pending', 'running'):
        raise ValueError(f"任务当前状态为 {task.status}，无法暂停")

    with _task_lock:
        evt = _task_events.get(task_id, {})
        event = evt.get('event')
        if event:
            event.clear()
    task.status = 'paused'
    db.session.commit()
    logger.info(f"Pipeline 任务 #{task_id} 已暂停")


def resume_task(task_id: int):
    task = GenerationTask.query.get(task_id)
    if not task:
        raise ValueError("任务不存在")
    if task.status != 'paused':
        raise ValueError(f"任务当前状态为 {task.status}，无法恢复")

    with _task_lock:
        evt = _task_events.get(task_id, {})
        event = evt.get('event')
        if event:
            event.set()
    task.status = 'running'
    db.session.commit()
    logger.info(f"Pipeline 任务 #{task_id} 已恢复")


def cancel_task(task_id: int):
    """取消 Pipeline 任务：设置取消标志，让线程在下次 wait() 时立即退出。"""
    task = GenerationTask.query.get(task_id)
    if not task:
        raise ValueError("任务不存在")
    if task.status in ('completed', 'failed', 'cancelled'):
        raise ValueError(f"任务已是终态 ({task.status})，无法取消")

    with _task_lock:
        evt = _task_events.get(task_id, {})
        cancel_flag = evt.get('cancel')
        if cancel_flag:
            cancel_flag.set()
        event = evt.get('event')
        if event and not cancel_flag:
            event.set()

    task.status = 'cancelled'
    db.session.commit()
    logger.info(f"Pipeline 任务 #{task_id} 已请求取消")


def _wait_or_cancel(task_id: int, event: threading.Event, cancel_flag: threading.Event,
                    task: GenerationTask, pause_on_wait: bool = True):
    """统一的 pause/resume/cancel 等待逻辑。

    返回 True 表示正常继续，返回 False 表示已取消应立即退出流水线。
    """
    if pause_on_wait and not event.is_set():
        task.status = 'paused'
        db.session.commit()

    while True:
        if cancel_flag.is_set():
            return False
        event.wait(timeout=2)
        if cancel_flag.is_set():
            return False
        if event.is_set():
            break

    task = GenerationTask.query.get(task_id)
    if task and task.status != 'cancelled':
        task.status = 'running'
        db.session.commit()
    return True


def _run_pipeline(app, task_id: int, volume_number: int,
                  event: threading.Event, cancel_flag: threading.Event):
    """流水线主逻辑。"""
    with app.app_context():
        task = GenerationTask.query.get(task_id)
        if not task:
            return

        novel = Novel.query.get(task.novel_id)
        if not novel:
            task.status = 'failed'
            task.progress = -1
            db.session.commit()
            return

        auto_continue = event.is_set()
        use_remote = _task_remote.get(task_id, False)
        volume = None

        try:
            task.current_step = 'outline'
            task.progress = 5
            db.session.commit()
            logger.info(f"任务{task_id}: 生成卷{volume_number}大纲...")
            volume_outline = generate_volume_outline(novel.id, volume_number, task.model,
                                                     use_remote=use_remote)
            volume = Volume.query.filter_by(novel_id=novel.id, volume_number=volume_number).first()
            if not volume:
                raise RuntimeError("卷大纲生成后未创建卷记录")
            volume.status = 'confirmed'
            task.volume_id = volume.id
            db.session.commit()

            if not auto_continue:
                task.status = 'paused'
                db.session.commit()
            if not _wait_or_cancel(task_id, event, cancel_flag, task, pause_on_wait=False):
                logger.info(f"任务{task_id} 取消于卷大纲后")
                return

            task = GenerationTask.query.get(task_id)
            volume = Volume.query.get(task.volume_id) if task.volume_id else None
            if not volume:
                raise RuntimeError("卷已被用户删除")

            start_chapter = int(volume_outline.get('start_chapter') or 1)
            end_chapter = int(volume_outline.get('end_chapter') or 0)
            total_chapters = end_chapter - start_chapter + 1
            if total_chapters <= 0:
                total_chapters = 20
            total_chapters = min(total_chapters, 200)

            task.current_step = 'chapter_outlines'
            task.progress = 15
            db.session.commit()
            for ch_num in range(1, total_chapters + 1):
                if cancel_flag.is_set():
                    logger.info(f"任务{task_id} 取消于第{ch_num}章大纲前")
                    return
                logger.info(f"任务{task_id}: 生成第{ch_num}章大纲 ({ch_num}/{total_chapters})")
                generate_chapter_outline(volume.id, ch_num, task.model, use_remote=use_remote)
                task.progress = min(60, 15 + ch_num / total_chapters * 45)
                db.session.commit()
                if not _wait_or_cancel(task_id, event, cancel_flag, task):
                    logger.info(f"任务{task_id} 取消于第{ch_num}章大纲后")
                    return

            task.current_step = 'content'
            task.progress = 61
            db.session.commit()
            chapters = Chapter.query.filter_by(volume_id=volume.id)\
                .order_by(Chapter.chapter_number).all()
            if not chapters:
                raise RuntimeError("本卷没有可生成的章节")
            for i, ch in enumerate(chapters):
                if ch.status == 'completed' and ch.content:
                    continue
                if cancel_flag.is_set():
                    logger.info(f"任务{task_id} 取消于第{ch.chapter_number}章正文前")
                    return
                logger.info(f"任务{task_id}: 生成第{ch.chapter_number}章正文 ({i+1}/{len(chapters)})")
                generate_content(ch.id, task.model, use_remote=use_remote)
                task.progress = min(97, 61 + (i + 1) / len(chapters) * 36)
                db.session.commit()
                if i < len(chapters) - 1:
                    _chapter_cooldown()
                if not _wait_or_cancel(task_id, event, cancel_flag, task):
                    logger.info(f"任务{task_id} 取消于第{ch.chapter_number}章正文后")
                    return

            task.current_step = 'summary'
            task.progress = 98
            db.session.commit()
            for ch in chapters:
                db.session.refresh(ch)
                if ch.status == 'completed' and not ch.detailed_summary:
                    generate_summary(ch.id, task.model, use_remote=use_remote)

            task.progress = 100
            task.status = 'completed'
            db.session.commit()
            logger.info(f"任务{task_id} 完成")

            try:
                generate_volume_summary(volume.id, task.model, use_remote=use_remote)
            except Exception as e:
                logger.warning(f"卷摘要生成失败: {e}")

        except Exception as e:
            db.session.rollback()
            task = GenerationTask.query.get(task_id)
            if task and task.status != 'cancelled':
                task.status = 'failed'
                task.progress = -1
                task.current_step = f'失败：{friendly_ai_error(e)[:120]}'
                db.session.commit()
            if task and task.status == 'cancelled':
                logger.info(f"任务{task_id} 已由用户取消，不视为失败")
            else:
                logger.exception(f"任务{task_id}失败: {e}")
        finally:
            with _task_lock:
                _task_events.pop(task_id, None)
                _task_remote.pop(task_id, None)