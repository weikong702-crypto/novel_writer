from flask_sqlalchemy import SQLAlchemy
from flask_cors import CORS
from flask import Flask, jsonify, request, g
import os
import uuid
import atexit
from dotenv import load_dotenv
from flask_migrate import Migrate
from flask_apscheduler import APScheduler
from utils.backup import create_backup
from loguru import logger

scheduler = APScheduler()

db = SQLAlchemy()
cors = CORS()
migrate = Migrate()

from models import *


load_dotenv()
BACKUP_DIR = os.environ.get('BACKUP_DIR', os.path.join(os.path.dirname(__file__), 'backups'))


class Config:
    SECRET_KEY = os.getenv('SECRET_KEY', 'weikongdexiaoshuo')

    # MySQL 连接字符串
    DB_USER = os.getenv('DB_USER', 'root')
    DB_PASSWORD = os.getenv('DB_PASSWORD', '')
    DB_HOST = os.getenv('DB_HOST', '127.0.0.1')
    DB_PORT = os.getenv('DB_PORT', '3306')
    DB_NAME = os.getenv('DB_NAME', 'novel_writer')
    SQLALCHEMY_DATABASE_URI = f'mysql+pymysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}?charset=utf8mb4&init_command=SET%20wait_timeout%3D28800%2C%20interactive_timeout%3D28800'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_POOL_SIZE = int(os.getenv('DB_POOL_SIZE', 10))
    SQLALCHEMY_MAX_OVERFLOW = int(os.getenv('DB_MAX_OVERFLOW', 20))
    SQLALCHEMY_POOL_RECYCLE = 1800
    SQLALCHEMY_POOL_PRE_PING = True

    # 备份目录
    BACKUP_DIR = BACKUP_DIR

    # Ollama
    OLLAMA_BASE_URL = os.getenv('OLLAMA_BASE_URL', 'http://127.0.0.1:11434')
    OLLAMA_MODEL = os.getenv('OLLAMA_MODEL', 'qwen2.5:7b')

    # 生成参数
    MAX_WORDS_PER_CHAPTER = 6000
    MIN_WORDS_PER_CHAPTER = 2500

    # AI 输出确定性：固定温度、固定 seed，并按输入缓存结果
    AI_CACHE_ENABLED = os.getenv('AI_CACHE_ENABLED', '1') == '1'
    AI_CACHE_DIR = os.getenv('AI_CACHE_DIR', os.path.join(os.path.dirname(__file__), 'ai_cache'))

    # 散热控制：本地模型每次推理后停顿若干秒，批量生成时每章之间再停顿一次，
    # 让风扇转速和温度有机会回落，避免连续几个小时满载。
    AI_CALL_COOLDOWN = float(os.getenv('AI_CALL_COOLDOWN', '3'))
    AI_CHAPTER_COOLDOWN = float(os.getenv('AI_CHAPTER_COOLDOWN', '20'))


def create_app(config_overrides=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if config_overrides:
        app.config.update(config_overrides)
    db.init_app(app)
    cors.init_app(app, expose_headers=['Content-Disposition'])
    migrate.init_app(app, db, compare_type=True)

    with app.app_context():
        db.create_all()

    # --- 请求追踪：每个请求分配唯一 request_id，贯穿日志 ---
    @app.before_request
    def _assign_request_id():
        g.request_id = request.headers.get('X-Request-ID') or uuid.uuid4().hex[:12]
        g.request_started_at = __import__('time').time()

    @app.after_request
    def _log_request(response):
        if request.path.startswith('/static'):
            return response
        duration = __import__('time').time() - getattr(g, 'request_started_at', 0)
        logger.info(
            f"[{g.get('request_id', '-')}] {request.method} {request.path} "
            f"-> {response.status_code} ({duration:.2f}s)"
        )
        response.headers['X-Request-ID'] = g.get('request_id', '')
        return response

    # --- 测试环境不启动定时任务和 Pipeline 恢复，避免后台线程干扰 ---
    if not app.config.get('TESTING'):
        scheduler.init_app(app)
        scheduler.start()

        @scheduler.task('cron', id='monthly_backup', day=1, hour=2, minute=0)
        def monthly_backup():
            with app.app_context():
                create_backup()

        # Pipeline 重启恢复：进程启动时把上次遗留的 running 任务重置为可恢复状态
        _recover_pipeline_tasks(app)

        # 榜单每日 04:00 刷新；启动时若已过 04:00 且缓存过期会立即补更新
        from services.trend_service import start_daily_scheduler
        start_daily_scheduler()

    # 蓝图
    from routes import register_blueprints
    register_blueprints(app)

    # 初始化默认 Skill 版本
    with app.app_context():
        from services.skill_service import init_default_skill
        init_default_skill()

    # 统一 JSON 错误输出
    from werkzeug.exceptions import HTTPException

    @app.errorhandler(HTTPException)
    def handle_http_error(e):
        return jsonify({'code': e.code, 'msg': e.description, 'data': None}), e.code

    @app.errorhandler(Exception)
    def handle_unexpected_error(e):
        app.logger.exception('未捕获异常')
        db.session.rollback()
        return jsonify({'code': 500, 'msg': '操作未完成，请刷新页面后重试；已保存的内容不会受影响', 'data': None}), 500

    # 注册进程退出钩子
    atexit.register(_on_shutdown)

    return app


def _recover_pipeline_tasks(app):
    """进程启动时扫描遗留的 running 任务，重置状态。

    如果需要重启执行，应在 PipelineView 前端显示「恢复任务」按钮由用户触发。
    这里只把 running 重置为 paused，避免后台线程不存在而永远卡死。
    """
    with app.app_context():
        from models import GenerationTask
        stuck_tasks = GenerationTask.query.filter(
            GenerationTask.status.in_(['running', 'paused']),
            GenerationTask.progress < 100
        ).all()
        count = len(stuck_tasks)
        if count > 0:
            logger.warning(f"发现 {count} 个遗留的 Pipeline 任务（上次进程可能异常退出）")
            for task in stuck_tasks:
                if task.status == 'running':
                    task.status = 'paused'
                    logger.warning(f"  任务 #{task.id} 已重置为 paused（卷 {task.volume_id}，进度 {task.progress:.0f}%）")
            db.session.commit()


def _on_shutdown():
    """进程退出时的清理动作：释放所有锁、关闭定时任务。"""
    try:
        force_release_all_locks()
        logger.info("进程退出：已清理所有锁")
    except Exception as e:
        logger.warning(f"进程退出清理锁失败: {e}")


def force_release_all_locks():
    from utils.locks import force_release_all
    force_release_all()