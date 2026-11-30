import os
import shutil
import subprocess
from datetime import datetime
from flask import current_app
from loguru import logger


def create_backup():
    """执行数据库备份（支持 MySQL 和 SQLite）"""
    backup_dir = current_app.config.get('BACKUP_DIR', 'backups')
    os.makedirs(backup_dir, exist_ok=True)

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    db_uri = current_app.config['SQLALCHEMY_DATABASE_URI']

    if db_uri.startswith('sqlite'):
        db_path = db_uri.split('sqlite:///', 1)[-1]
        if not os.path.isabs(db_path):
            db_path = os.path.join(current_app.root_path, db_path)
        backup_file = os.path.join(backup_dir, f'db_backup_{timestamp}.sqlite')
        shutil.copy2(db_path, backup_file)
        logger.info(f"SQLite 备份完成: {backup_file}")

    elif db_uri.startswith('mysql'):
        # 实际 URI 为 mysql+pymysql://，必须用 SQLAlchemy 解析，不能手写正则
        from sqlalchemy.engine.url import make_url
        url = make_url(db_uri)
        backup_file = os.path.join(backup_dir, f'db_backup_{timestamp}.sql')
        cmd = [
            'mysqldump',
            f'-u{url.username}',
            f'-p{url.password}',
            f'-h{url.host}',
            f'-P{url.port or 3306}',
            url.database,
            '--routines',
            '--triggers',
            '--single-transaction',
        ]
        with open(backup_file, 'w', encoding='utf-8') as f:
            result = subprocess.run(cmd, stdout=f, stderr=subprocess.PIPE)
        if result.returncode != 0:
            detail = result.stderr.decode('utf-8', errors='ignore')
            raise RuntimeError(f"mysqldump 执行失败: {detail}")
        logger.info(f"MySQL 备份完成: {backup_file}")
    else:
        raise ValueError(f"不支持的数据库类型: {db_uri}")

    # 保留最近 12 个备份，删除旧的
    backups = sorted(f for f in os.listdir(backup_dir) if f.startswith('db_backup_'))
    while len(backups) > 12:
        old = backups.pop(0)
        os.remove(os.path.join(backup_dir, old))
        logger.info(f"删除旧备份: {old}")

    return backup_file
