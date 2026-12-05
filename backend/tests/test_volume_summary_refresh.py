"""卷摘要自动重算的守卫逻辑测试：只有整卷写完才触发，缺章或缺摘要都跳过。"""
from config import db
from models.novel import Chapter, Volume
from services import summary_compression


def _make_volume(with_summary=True, planned=None):
    from models.novel import Novel
    novel = Novel(title='卷摘要测试', global_summary='总纲')
    db.session.add(novel)
    db.session.commit()
    vol = Volume(novel_id=novel.id, volume_number=1, title='第一卷',
                 planned_chapters=planned or 0)
    db.session.add(vol)
    db.session.commit()
    for num in (1, 2):
        ch = Chapter(volume_id=vol.id, chapter_number=num, title=f'第{num}章',
                     content='正文内容', status='completed',
                     detailed_summary='摘要' if with_summary else '')
        db.session.add(ch)
    db.session.commit()
    return vol


def test_refresh_skips_when_any_chapter_missing_summary(app, monkeypatch):
    called = {'n': 0}
    monkeypatch.setattr(summary_compression, 'generate_volume_summary',
                        lambda *a, **k: called.__setitem__('n', called['n'] + 1))
    vol = _make_volume(with_summary=False)
    assert summary_compression.refresh_volume_summary_if_complete(vol.id, 'fake') is False
    assert called['n'] == 0


def test_refresh_skips_when_volume_not_fully_written(app, monkeypatch):
    called = {'n': 0}
    monkeypatch.setattr(summary_compression, 'generate_volume_summary',
                        lambda *a, **k: called.__setitem__('n', called['n'] + 1))
    vol = _make_volume(with_summary=True, planned=5)  # 规划 5 章，实际只有 2 章
    assert summary_compression.refresh_volume_summary_if_complete(vol.id, 'fake') is False
    assert called['n'] == 0


def test_refresh_runs_once_when_volume_complete(app, monkeypatch):
    called = {'n': 0}

    def fake_summary(volume_id, model, use_remote=False):
        called['n'] += 1

    monkeypatch.setattr(summary_compression, 'generate_volume_summary', fake_summary)
    vol = _make_volume(with_summary=True, planned=2)
    assert summary_compression.refresh_volume_summary_if_complete(vol.id, 'fake') is True
    assert called['n'] == 1


def test_refresh_returns_false_for_unknown_volume(app):
    assert summary_compression.refresh_volume_summary_if_complete(99999, 'fake') is False
