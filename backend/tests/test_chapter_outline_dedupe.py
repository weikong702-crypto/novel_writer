import pytest

import agents.chapter_agent as chapter_agent
from config import db
from models import Chapter, Volume


EXISTING = [
    {'chapter_number': 1, 'title': '旧货市场的低语',
     'outline': '本章核心事件：主角在旧货市场发现被篡改的遗体照片。', 'has_content': True},
    {'chapter_number': 2, 'title': '禁忌的触碰',
     'outline': '本章核心事件：主角触碰禁忌物品触发厉鬼追杀。', 'has_content': True},
]


def test_too_similar_detects_same_title_and_event():
    assert chapter_agent._too_similar('黄金下的低语', '黄金下的低语', title_mode=True)
    assert chapter_agent._too_similar('影子的裂痕', '影子裂痕', title_mode=True)
    assert not chapter_agent._too_similar('旧货市场的低语', '殡仪馆的夜班化妆师', title_mode=True)


def test_find_outline_conflict_reports_duplicate_title():
    result = {'title': '黄金下的低语', 'core_event': '主角在废弃仓库里找到新的线索。'}
    conflict = chapter_agent._find_outline_conflict(
        result, EXISTING + [{'chapter_number': 3, 'title': '黄金下的低语',
                             'outline': '本章核心事件：别的内容。'}])
    assert '黄金下的低语' in conflict


def test_find_outline_conflict_reports_duplicate_event():
    result = {'title': '全新的标题', 'core_event': '主角在旧货市场发现被篡改的遗体照片。'}
    conflict = chapter_agent._find_outline_conflict(result, EXISTING)
    assert '核心事件' in conflict


def test_find_outline_conflict_skips_self():
    result = {'title': '旧货市场的低语', 'core_event': '主角在旧货市场发现被篡改的遗体照片。'}
    assert chapter_agent._find_outline_conflict(result, EXISTING, exclude_number=1) == ''


def test_chapter_anchor_hint_distributes_key_events():
    volume_data = {'key_events': ['事件一', '事件二', '事件三', '事件四', '事件五']}
    hint_first = chapter_agent._chapter_anchor_hint(volume_data, 1, 20)
    hint_last = chapter_agent._chapter_anchor_hint(volume_data, 20, 20)
    assert '事件一' in hint_first
    assert '事件五' in hint_last


def test_generate_chapter_outline_rejects_repeated_outline(app, sample, monkeypatch):
    volume = Volume.query.get(sample['volume_id'])
    volume.status = 'confirmed'
    volume.planned_chapters = 3
    first = Chapter.query.filter_by(volume_id=sample['volume_id'], chapter_number=1).first()
    first.title = '旧货市场的低语'
    first.outline = '本章核心事件：主角在旧货市场发现被篡改的遗体照片。'
    db.session.commit()

    monkeypatch.setattr(chapter_agent, 'build_story_context', lambda novel: '')
    monkeypatch.setattr(chapter_agent, 'get_section', lambda key: '{title}{volume_number}{volume_title}'
                        '{volume_core_conflict}{volume_key_events}{existing_chapters}'
                        '{chapter_number}{total_chapters_in_volume}')

    calls = {'n': 0}

    def fake_call(**kwargs):
        calls['n'] += 1
        return {
            'title': '旧货市场的低语',
            'core_event': '主角在旧货市场发现被篡改的遗体照片。',
            'characters_involved': ['主角'],
            'key_dialogue_or_action': '翻找照片。',
            'emotional_tone': '紧张',
            'cliffhanger': '照片背后出现血字。',
            'estimated_words': 3000,
        }

    monkeypatch.setattr(chapter_agent, 'call_ollama', fake_call)

    with pytest.raises(ValueError) as exc:
        chapter_agent.generate_chapter_outline(sample['volume_id'], 3, 'test-model')
    assert '重复' in str(exc.value)
    assert calls['n'] == 3
    assert Chapter.query.filter_by(volume_id=sample['volume_id'], chapter_number=3).first() is None


def test_generate_chapter_outline_saves_when_unique(app, sample, monkeypatch):
    volume = Volume.query.get(sample['volume_id'])
    volume.status = 'confirmed'
    volume.planned_chapters = 3
    db.session.commit()

    monkeypatch.setattr(chapter_agent, 'build_story_context', lambda novel: '')
    monkeypatch.setattr(chapter_agent, 'get_section', lambda key: '{title}{volume_number}{volume_title}'
                        '{volume_core_conflict}{volume_key_events}{existing_chapters}'
                        '{chapter_number}{total_chapters_in_volume}')
    monkeypatch.setattr(chapter_agent, 'call_ollama', lambda **kwargs: {
        'title': '殡仪馆的夜班',
        'core_event': '主角在殡仪馆接第一具无主遗体，发现化妆师留下的暗号。',
        'characters_involved': ['主角'],
        'key_dialogue_or_action': '掀开白布。',
        'emotional_tone': '压抑',
        'cliffhanger': '暗号指向明天的第三具遗体。',
        'estimated_words': 3200,
    })

    result = chapter_agent.generate_chapter_outline(sample['volume_id'], 3, 'test-model')
    assert result['title'] == '殡仪馆的夜班'
    saved = Chapter.query.filter_by(volume_id=sample['volume_id'], chapter_number=3).first()
    assert saved is not None and saved.outline.startswith('本章核心事件：')


def test_batch_outline_rejects_duplicate_plan(app, sample, monkeypatch):
    volume = Volume.query.get(sample['volume_id'])
    volume.status = 'confirmed'
    db.session.commit()

    monkeypatch.setattr(chapter_agent, 'build_story_context', lambda novel: '')
    monkeypatch.setattr(chapter_agent, 'get_section', lambda key: '{total_chapters}'
                        '{volume_number}{volume_title}{volume_outline}{existing_chapters}')
    duplicated = {
        'title': '影子的裂痕',
        'core_event': '主角在仓库里发现自己的影子开始独立行动。',
        'characters_involved': ['主角'],
        'key_dialogue_or_action': '影子抬手。',
        'emotional_tone': '恐惧',
        'cliffhanger': '影子先走了一步。',
        'estimated_words': 3000,
    }
    monkeypatch.setattr(chapter_agent, 'call_ollama',
                        lambda **kwargs: {'chapters': [duplicated, dict(duplicated)]})

    with pytest.raises(ValueError) as exc:
        chapter_agent.generate_batch_chapter_outlines(sample['volume_id'], 3, 'test-model')
    assert '重复' in str(exc.value)
    assert Chapter.query.filter_by(volume_id=sample['volume_id'], chapter_number=3).first() is None


def test_too_similar_catches_paraphrased_duplicate_event():
    """换皮重写（只替换几个字）的核心事件，12 字切片重合应被判重复——
    这是《鬼鬼鬼》第3/4/7章曾被漏判的根因。"""
    base = ('林默在旧货市场深处发现被篡改的遗体照片后，试图逃离现场却触发了'
            '厉鬼未做完妆的规则。他被迫与这只鬼建立联系。')
    paraphrase = ('林默在旧货市场深处发现被篡改的遗体照片后，试图逃离却触发了'
                  '厉鬼未做完妆的规则。他被迫与这只鬼建立联系。')
    assert chapter_agent._too_similar(base, paraphrase) is True


def test_too_similar_accepts_genuinely_different_event():
    a = '林默在旧货市场深处发现被篡改的遗体照片，触发厉鬼追杀。'
    b = '林默在殡仪馆冷库的镜子里看到一个不属于自己的倒影。'
    assert chapter_agent._too_similar(a, b) is False


def test_extract_core_event_parses_stored_outline():
    outline = '本章核心事件：主角在仓库发现自己的影子独立行动。\n出场角色：主角'
    assert chapter_agent._extract_core_event(outline) == '主角在仓库发现自己的影子独立行动。'
    assert chapter_agent._extract_core_event('没有标记的旧文本') == ''