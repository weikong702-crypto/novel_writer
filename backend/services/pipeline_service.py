import threading
from flask import current_app
from loguru import logger
from config import db
from models import Novel, Volume, Chapter, GenerationTask
from agents.volume_agent import generate_volume_outline
from agents.chapter_agent import generate_chapter_outline
from agents.content_agent import generate_content
from agents.summary_agent import generate_summary
from services.summary_compression import generate_volume_summary

_task_events = {}
_task_lock = threading.Lock()


def start_volume_pipeline(novel_id: int, volume_number: int, model: str, auto_continue: bool = False) -> int:
    """启动整卷生成流水线，返回 task_id"""
    novel = Novel.query.get(novel_id)
    if not novel:
        raise ValueError("小说不存在")

    task = GenerationTask(
        novel_id=novel_id,
        task_type='volume',
        status='running',
        current_step='outline',
        progress=0,
        model=model
    )
    db.session.add(task)
    db.session.commit()
    task_id = task.id

    # 线程内没有请求上下文，必须把真实 app 对象传进去
    app = current_app._get_current_object()
    # 先注册事件再启动线程，避免 pause/resume 在注册前调用而失效
    event = threading.Event()
    if auto_continue:
        event.set()
    with _task_lock:
        _task_events[task_id] = event

    thread = threading.Thread(
        target=_run_pipeline,
        args=(app, task_id, volume_number, event),
        daemon=True
    )
    thread.start()
    return task_id


def pause_task(task_id: int):
    task = GenerationTask.query.get(task_id)
    if not task:
        raise ValueError("任务不存在")
    if task.status not in ('pending', 'running'):
        raise ValueError(f"任务当前状态为 {task.status}，无法暂停")

    with _task_lock:
        event = _task_events.get(task_id)
        if event:
            event.clear()
    task.status = 'paused'
    db.session.commit()


def resume_task(task_id: int):
    task = GenerationTask.query.get(task_id)
    if not task:
        raise ValueError("任务不存在")
    if task.status != 'paused':
        raise ValueError(f"任务当前状态为 {task.status}，无法恢复")

    with _task_lock:
        event = _task_events.get(task_id)
        if event:
            event.set()
    task.status = 'running'
    db.session.commit()


def _run_pipeline(app, task_id: int, volume_number: int, event: threading.Event):
    """流水线主逻辑（auto_continue 通过 event 是否已 set 表达）"""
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

        volume = None
        try:
            # Step 1: 生成卷大纲（会创建卷记录）
            task.current_step = 'outline'
            task.progress = 5
            db.session.commit()
            logger.info(f"任务{task_id}: 生成卷{volume_number}大纲...")
            volume_outline = generate_volume_outline(novel.id, volume_number, task.model)
            volume = Volume.query.filter_by(novel_id=novel.id, volume_number=volume_number).first()
            if not volume:
                raise RuntimeError("卷大纲生成后未创建卷记录")
            task.volume_id = volume.id
            db.session.commit()

            if not auto_continue:
                task.status = 'paused'
                db.session.commit()
            # 事件已 set 时立即返回；auto_continue=false 时会在此等待 resume
            event.wait()
            task = GenerationTask.query.get(task_id)
            if not task:
                return
            task.status = 'running'
            db.session.commit()
            volume = Volume.query.get(task.volume_id)
            if not volume:
                raise RuntimeError("卷已被用户删除")

            # Step 2: 生成所有章节大纲
            start_chapter = int(volume_outline.get('start_chapter') or 1)
            end_chapter = int(volume_outline.get('end_chapter') or 0)
            total_chapters = end_chapter - start_chapter + 1
            if total_chapters <= 0:
                total_chapters = 20
            total_chapters = min(total_chapters, 200)  # 防御异常大纲

            task.current_step = 'chapter_outlines'
            task.progress = 15
            db.session.commit()
            for ch_num in range(1, total_chapters + 1):
                logger.info(f"任务{task_id}: 生成第{ch_num}章大纲 ({ch_num}/{total_chapters})")
                generate_chapter_outline(volume.id, ch_num, task.model)
                task.progress = min(60, 15 + ch_num / total_chapters * 45)
                db.session.commit()
                if not event.is_set():
                    task.status = 'paused'
                    db.session.commit()
                event.wait()
                task.status = 'running'
                db.session.commit()

            # Step 3: 逐章生成正文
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
                logger.info(f"任务{task_id}: 生成第{ch.chapter_number}章正文 ({i+1}/{len(chapters)})")
                generate_content(ch.id, task.model)
                task.progress = min(97, 61 + (i + 1) / len(chapters) * 36)
                db.session.commit()
                if not event.is_set():
                    task.status = 'paused'
                    db.session.commit()
                event.wait()
                task.status = 'running'
                db.session.commit()

            # Step 4: 生成摘要（自动）
            task.current_step = 'summary'
            task.progress = 98
            db.session.commit()
            for ch in chapters:
                db.session.refresh(ch)
                if ch.status == 'completed' and not ch.detailed_summary:
                    generate_summary(ch.id, task.model)

            task.progress = 100
            task.status = 'completed'
            db.session.commit()
            logger.info(f"任务{task_id} 完成")

            try:
                generate_volume_summary(volume.id, task.model)
            except Exception as e:
                logger.warning(f"卷摘要生成失败: {e}")

        except Exception as e:
            db.session.rollback()
            task = GenerationTask.query.get(task_id)
            if task:
                task.status = 'failed'
                task.progress = -1
                db.session.commit()
            logger.exception(f"任务{task_id}失败: {e}")
        finally:
            with _task_lock:
                _task_events.pop(task_id, None)
