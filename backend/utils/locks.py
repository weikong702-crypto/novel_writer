import threading
import time
from loguru import logger


class _NovelLockManager:
    def __init__(self):
        self._locks = {}
        self._meta_lock = threading.Lock()

    def _get_lock(self, key):
        with self._meta_lock:
            if key not in self._locks:
                self._locks[key] = threading.Lock()
            return self._locks[key]

    def acquire(self, key, timeout=30):
        lock = self._get_lock(key)
        acquired = lock.acquire(timeout=timeout)
        if not acquired:
            logger.warning(f"锁获取超时: {key} (等待 {timeout}s)")
        return acquired

    def release(self, key):
        lock = self._locks.get(key)
        if lock and lock.locked():
            lock.release()


_lock_mgr = _NovelLockManager()


def with_novel_lock(novel_id, timeout=30):
    """装饰器：按 novel_id 串行化函数调用，防止同一小说被多个 Pipeline 操作。"""
    key = f"novel:{novel_id}"

    def decorator(func):
        def wrapper(*args, **kwargs):
            if not _lock_mgr.acquire(key, timeout):
                from utils.response import error
                return error('该小说正在进行生成任务，请稍后再试', code=409)
            try:
                return func(*args, **kwargs)
            finally:
                _lock_mgr.release(key)

        wrapper.__name__ = func.__name__
        return wrapper

    return decorator


def try_chapter_lock(chapter_id, timeout=5):
    """尝试获取章节锁，返回 (是否获取成功, 锁上下文管理器)。"""
    key = f"chapter:{chapter_id}"
    lock = _lock_mgr._get_lock(key)
    acquired = lock.acquire(timeout=timeout)
    return acquired, lock


def release_chapter_lock(chapter_id):
    key = f"chapter:{chapter_id}"
    _lock_mgr.release(key)


def force_release_all():
    """进程退出时强制释放所有锁。"""
    with _lock_mgr._meta_lock:
        for k, lock in _lock_mgr._locks.items():
            if lock.locked():
                lock.release()
        _lock_mgr._locks.clear()


# 全局模型调用闸门：同一时刻只允许一个本地推理任务占用显卡。
# 流水线、单章生成、润色、一致性检查同时触发时，多路并发会让显存打满、
# 风扇长期满转甚至直接把驱动跑崩，因此必须串行。
_model_lock = threading.Lock()


def acquire_model_slot(timeout=1800):
    acquired = _model_lock.acquire(timeout=timeout)
    if not acquired:
        logger.warning(f"等待模型空闲超时 ({timeout}s)")
    return acquired


def release_model_slot():
    if _model_lock.locked():
        try:
            _model_lock.release()
        except RuntimeError:
            pass