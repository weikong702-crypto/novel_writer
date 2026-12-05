import json

import pytest

from agents import short_content_agent, modify_agent
from agents.short_content_agent import plan_segments
from config import db
from models.novel import Chapter, ChapterVersion, Foreshadowing, Novel, Volume


def _payload(resp):
    return json.loads(resp.data.decode('utf-8'))


def _create_short(client, target_words=6000, title='短篇测试'):
    body = _payload(client.post('/api/novels', json={
        'title': title, 'setting': '雨夜的旧书店', 'outline': '一个关于告别与重逢的故事。',
        'writing_mode': 'short', 'target_words': target_words,
    }))
    assert body['code'] == 200
    return body['data']


def _short_text(n=700):
    return ('雨声敲着窗沿。林舟把旧书放回架上，指尖停了一瞬。' * (n // 20 + 1))[:n]


# ---------------- 分段算法 ----------------

@pytest.mark.parametrize('target, expected', [
    (3000, [1500, 1500]),
    (3001, [1501, 1500]),
    (6000, [3000, 3000]),
    (6001, [3001, 3000]),
    (20000, [5000, 5000, 5000, 5000]),
])
def test_plan_segments_balanced(target, expected):
    segments = plan_segments(target)
    assert segments == expected
    assert sum(segments) == target
    assert max(segments) - min(segments) <= 1


@pytest.mark.parametrize('bad', [True, 2999, 20001, 'abc', 6000.5])
def test_target_words_validation_rejects(bad):
    with pytest.raises(ValueError):
        plan_segments(bad)


# ---------------- 创建与容器 ----------------

def test_create_short_novel_builds_single_container(client):
    data = _create_short(client)
    assert data['writing_mode'] == 'short'
    assert data['target_words'] == 6000
    assert data['content_chapter_id']

    novel = Novel.query.get(data['id'])
    assert novel.writing_mode == 'short'
    volumes = Volume.query.filter_by(novel_id=novel.id).all()
    chapters = Chapter.query.filter_by(volume_id=volumes[0].id).all()
    assert len(volumes) == 1 and volumes[0].title == '短篇正文'
    assert len(chapters) == 1 and chapters[0].title == novel.title
    assert chapters[0].id == data['content_chapter_id']

    detail = _payload(client.get(f'/api/novels/{novel.id}'))['data']
    assert detail['content_chapter_id'] == chapters[0].id

    listed = next(n for n in _payload(client.get('/api/novels'))['data'] if n['id'] == novel.id)
    assert listed['volume_count'] == 0 and listed['chapter_count'] == 0


def test_create_short_defaults_and_bad_words(client):
    data = _payload(client.post('/api/novels', json={
        'title': '默认短篇', 'writing_mode': 'short'
    }))['data']
    assert data['target_words'] == 6000

    body = _payload(client.post('/api/novels', json={
        'title': '越界短篇', 'writing_mode': 'short', 'target_words': 20001
    }))
    assert body['code'] == 400
    assert Novel.query.filter_by(title='越界短篇').first() is None


def test_short_mode_cannot_switch(client):
    data = _create_short(client)
    body = _payload(client.put(f'/api/novels/{data["id"]}', json={'writing_mode': 'long'}))
    assert body['code'] == 400
    assert Novel.query.get(data['id']).writing_mode == 'short'


def test_long_novel_defaults_and_accepts_target_words(client):
    """长篇现在用 target_words 表示全书目标字数：默认约 100 万，且可随时调高。"""
    nid = _payload(client.post('/api/novels', json={'title': '长篇'}))['data']['id']
    assert Novel.query.get(nid).target_words == 1_000_000

    body = _payload(client.put(f'/api/novels/{nid}', json={'target_words': 1_500_000}))
    assert body['code'] == 200
    assert Novel.query.get(nid).target_words == 1_500_000


# ---------------- 章节形态与保护 ----------------

def test_short_chapter_payload_hides_long_structure(client):
    data = _create_short(client)
    chapter = _payload(client.get(f'/api/chapters/{data["content_chapter_id"]}'))['data']
    assert chapter['writing_mode'] == 'short'
    assert chapter['target_words'] == 6000
    assert chapter['title'] == '短篇测试'
    assert chapter['volume_title'] == ''
    assert chapter['cliffhanger'] == ''
    assert chapter['prev_chapter_id'] is None
    assert chapter['next_chapter_id'] is None


def test_short_container_is_protected(client):
    data = _create_short(client)
    novel = Novel.query.get(data['id'])
    volume = Volume.query.filter_by(novel_id=novel.id).first()
    cid = data['content_chapter_id']

    assert _payload(client.post(
        f'/api/chapters/volumes/{volume.id}/chapters', json={'title': '加更'}))['code'] == 400
    assert _payload(client.delete(f'/api/chapters/{cid}'))['code'] == 400
    assert _payload(client.delete(f'/api/volumes/{volume.id}'))['code'] == 400
    assert _payload(client.put(f'/api/volumes/{volume.id}', json={'title': '改名'}))['code'] == 400
    assert _payload(client.post(
        f'/api/chapters/volumes/{volume.id}/generate-outlines', json={'model': 'x'}))['code'] == 400
    assert _payload(client.post(
        f'/api/chapters/{cid}/generate-summary', json={'model': 'x'}))['code'] == 400
    assert _payload(client.post(
        f'/api/volumes/novels/{novel.id}/volumes', json={'title': '新卷'}))['code'] == 400


# ---------------- 分段生成 ----------------

def test_short_outline_generation_saves_plain_text(client, monkeypatch):
    from agents import outline_agent

    data = _payload(client.post('/api/novels', json={
        'title': '大纲短篇', 'writing_mode': 'short', 'target_words': 3000
    }))['data']
    monkeypatch.setattr(outline_agent, 'call_ollama',
                        lambda **kw: '开端：林舟回到旧书店。\n\n结局：他放下遗憾离开。')

    body = _payload(client.post(
        f'/api/novels/{data["id"]}/generate-outline',
        json={'model': 'fake'}))
    assert body['code'] == 200
    assert body['data']['writing_mode'] == 'short'
    assert body['data']['target_words'] == 3000
    assert body['msg'] == '短篇大纲生成成功'
    assert Novel.query.get(data['id']).outline.startswith('开端：林舟')


def test_short_generation_saves_completed_without_long_postprocess(client, monkeypatch):
    data = _create_short(client, target_words=6000)
    cid = data['content_chapter_id']
    calls = []

    def fake_call(**kwargs):
        calls.append(kwargs)
        return _short_text()

    monkeypatch.setattr(short_content_agent, 'call_ollama', fake_call)
    monkeypatch.setattr(short_content_agent, '_rewrite_ai_style',
                        lambda text, *a, **kw: (text, 0))

    body = _payload(client.post(
        f'/api/chapters/{cid}/generate-content',
        json={'model': 'fake', 'style_rewrite': True}))
    assert body['code'] == 200
    result = body['data']
    assert result['writing_mode'] == 'short'
    assert result['total_segments'] >= 2
    assert result['postprocess_summary'] is None
    assert result['next_chapter_id'] is None and result['cliffhanger'] == ''
    assert calls and all(c['temperature'] == 0 for c in calls)

    chapter = Chapter.query.get(cid)
    assert chapter.status == 'completed'
    assert chapter.content and chapter.cliffhanger == ''
    assert Foreshadowing.query.filter_by(chapter_id=cid).count() == 0


def test_short_generation_requires_outline(client):
    data = _payload(client.post('/api/novels', json={
        'title': '无大纲短篇', 'writing_mode': 'short'
    }))['data']
    body = _payload(client.post(
        f'/api/chapters/{data["content_chapter_id"]}/generate-content',
        json={'model': 'fake'}))
    assert body['code'] == 400
    assert '大纲' in body['msg']


def test_short_generation_failure_keeps_draft(client, monkeypatch):
    data = _create_short(client)
    cid = data['content_chapter_id']
    chapter = Chapter.query.get(cid)
    chapter.content = '已有草稿内容'
    db.session.commit()

    def boom(**kwargs):
        raise RuntimeError('模型服务异常')

    monkeypatch.setattr(short_content_agent, 'call_ollama', boom)
    body = _payload(client.post(
        f'/api/chapters/{cid}/generate-content',
        json={'model': 'fake', 'style_rewrite': False}))
    assert body['code'] == 500
    assert '草稿' in body['msg']
    assert Chapter.query.get(cid).content == '已有草稿内容'


def test_short_stream_interruption_keeps_generated_draft(client, monkeypatch):
    data = _create_short(client, target_words=6000)
    cid = data['content_chapter_id']
    monkeypatch.setattr(short_content_agent, 'call_ollama', lambda **kw: _short_text())

    generator = short_content_agent.iter_generate_short_content(
        cid, 'fake', stream=False, style_rewrite=False)
    for event in generator:
        if event.get('type') == 'segment_end':
            generator.close()  # 模拟 SSE 中途断开
            break

    chapter = Chapter.query.get(cid)
    assert chapter.status == 'draft'
    assert chapter.content
    assert chapter.cliffhanger == ''


# ---------------- 整篇润色候选 ----------------

def test_split_polish_blocks_preserves_paragraphs_and_sentences():
    paragraphs = ['第一段。' * 400, '第二段。' * 400]
    blocks = modify_agent._split_short_polish_blocks('\n\n'.join(paragraphs))
    assert len(blocks) >= 2
    assert all(len(text) <= 2500 for text, _ in blocks)
    assert all(text.endswith('。') for text, _ in blocks)
    # 段落切分后重新拼接应能还原原有分隔结构
    rebuilt = ''.join((sep if i else '') + text for i, (text, sep) in enumerate(blocks))
    assert '第一段。' in rebuilt and '第二段。' in rebuilt


def test_short_polish_allows_empty_instruction(client, monkeypatch):
    data = _create_short(client)
    cid = data['content_chapter_id']
    chapter = Chapter.query.get(cid)
    chapter.content = '原稿第一段。'
    chapter.status = 'completed'
    db.session.commit()

    monkeypatch.setattr(modify_agent, 'call_ollama', lambda **kw: '润色后的文本。')
    body = _payload(client.post(
        f'/api/chapters/{cid}/modify', json={'model': 'fake', 'instruction': ''}))
    assert body['code'] == 200
    assert body['data']['requires_confirmation'] is True
    assert Chapter.query.get(cid).content == '原稿第一段。'


def test_short_polish_error_message_is_friendly(client, monkeypatch):
    from services.ai_service import AIServiceError

    data = _create_short(client)
    cid = data['content_chapter_id']
    chapter = Chapter.query.get(cid)
    chapter.content = '原稿第一段。'
    chapter.status = 'completed'
    db.session.commit()

    def boom(**kwargs):
        raise AIServiceError('远程 API 调用失败: 500 internal server error')

    monkeypatch.setattr(modify_agent, 'call_ollama', boom)
    body = _payload(client.post(
        f'/api/chapters/{cid}/modify', json={'model': 'fake'}))
    assert body['code'] == 400
    assert body['msg'] == '短篇润色失败，请检查模型服务后重试；正文未被修改'
    assert 'internal' not in body['msg'] and 'Traceback' not in body['msg']
    assert Chapter.query.get(cid).content == '原稿第一段。'


def test_short_polish_returns_candidate_and_saves_on_confirm(client, monkeypatch):
    data = _create_short(client)
    cid = data['content_chapter_id']
    chapter = Chapter.query.get(cid)
    chapter.content = '原稿第一段。\n\n原稿第二段。'
    chapter.status = 'completed'
    db.session.commit()

    polished = []

    def fake_call(**kwargs):
        polished.append(kwargs['temperature'])
        return '润色后的文本。'

    monkeypatch.setattr(modify_agent, 'call_ollama', fake_call)
    body = _payload(client.post(
        f'/api/chapters/{cid}/modify', json={'model': 'fake', 'instruction': '减少重复'}))
    assert body['code'] == 200
    assert body['data']['requires_confirmation'] is True
    assert body['data']['content'] == '润色后的文本。'
    assert polished == [0]
    assert Chapter.query.get(cid).content == '原稿第一段。\n\n原稿第二段。'

    saved = _payload(client.put(f'/api/chapters/{cid}', json={
        'title': '短篇测试', 'content': '润色后的文本。'
    }))
    assert saved['code'] == 200
    assert Chapter.query.get(cid).content == '润色后的文本。'
    versions = ChapterVersion.query.filter_by(chapter_id=cid).all()
    assert versions and versions[0].content == '原稿第一段。\n\n原稿第二段。'


# ---------------- 下载 ----------------

def test_short_download_txt(client):
    data = _create_short(client)
    cid = data['content_chapter_id']
    chapter = Chapter.query.get(cid)
    chapter.content = '第一段内容。\n\n第二段内容。'
    chapter.status = 'completed'
    db.session.commit()

    resp = client.get(f'/api/novels/{data["id"]}/download')
    assert resp.status_code == 200
    text = resp.data.decode('utf-8')
    assert '短篇测试' in text
    assert '第一段内容' in text
    assert '短篇正文' not in text