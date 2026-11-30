import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import create_app, db  # noqa: E402
from models.novel import Novel, Volume, Chapter  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    application = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': f'sqlite:///{tmp_path / "test.db"}',
        'BACKUP_DIR': str(tmp_path / 'backups'),
        'AI_CACHE_DIR': str(tmp_path / 'ai_cache'),
        'WTF_CSRF_ENABLED': False,
    })
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def sample(app):
    """创建一本小说 / 一卷 / 两章，返回 id 字典"""
    novel = Novel(title='测试小说', global_summary='总纲内容', setting='现代都市')
    db.session.add(novel)
    db.session.commit()

    volume = Volume(novel_id=novel.id, volume_number=1, title='第一卷', summary='卷纲')
    db.session.add(volume)
    db.session.commit()

    ch1 = Chapter(volume_id=volume.id, chapter_number=1, title='第一章',
                  outline='章纲1', content='第一段。\n\n第二段。', status='completed')
    ch2 = Chapter(volume_id=volume.id, chapter_number=2, title='第二章',
                  outline='章纲2', content='', status='draft')
    db.session.add_all([ch1, ch2])
    db.session.commit()

    return {
        'novel_id': novel.id,
        'volume_id': volume.id,
        'chapter1_id': ch1.id,
        'chapter2_id': ch2.id,
    }
