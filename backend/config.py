from flask_sqlalchemy import SQLAlchemy
from flask_cors import CORS
from flask import Flask, jsonify
import os
from dotenv import load_dotenv
from flask_migrate import Migrate
from flask_apscheduler import APScheduler
from utils.backup import create_backup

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


def create_app(config_overrides=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if config_overrides:
        app.config.update(config_overrides)
    db.init_app(app)
    cors.init_app(app)
    migrate.init_app(app, db, compare_type=True) # 初始化迁移工具

    # 测试环境不启动定时任务，避免后台线程干扰
    if not app.config.get('TESTING'):
        scheduler.init_app(app)
        scheduler.start()

        # 每月1日凌晨2点执行备份
        @scheduler.task('cron', id='monthly_backup', day=1, hour=2, minute=0)
        def monthly_backup():
            with app.app_context():
                create_backup()

    #蓝图
    from routes import register_blueprints
    register_blueprints(app)

    # 建表（仅创建缺失的表，不影响已有表）并初始化默认 Skill 版本
    with app.app_context():
        db.create_all()
        from services.skill_service import init_default_skill
        init_default_skill()

    # 统一 JSON 错误输出，避免前端拿到 HTML 错误页
    from werkzeug.exceptions import HTTPException

    @app.errorhandler(HTTPException)
    def handle_http_error(e):
        return jsonify({'code': e.code, 'msg': e.description, 'data': None}), e.code

    @app.errorhandler(Exception)
    def handle_unexpected_error(e):
        app.logger.exception('未捕获异常')
        db.session.rollback()
        return jsonify({'code': 500, 'msg': '操作未完成，请刷新页面后重试；已保存的内容不会受影响', 'data': None}), 500

    return app