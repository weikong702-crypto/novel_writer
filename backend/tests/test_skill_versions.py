import json

from config import db
from models.novel import SkillVersion, SkillFeedbackLog


def _payload(resp):
    return json.loads(resp.data.decode('utf-8'))


def _all_keys_equivalent():
    """全部默认 key 的 get_section 都应等于代码内默认常量"""
    from agents import (content_agent, chapter_agent, outline_agent,
                        summary_agent, volume_agent, foreshadow_agent, modify_agent,
                        short_content_agent)
    from services import skill_service, summary_compression, character_tracker, consistency_checker
    mapping = {
        'content.anti_ai_rules': content_agent.ANTI_AI_RULES,
        'content.first_segment': content_agent.FIRST_SEGMENT_PROMPT,
        'content.continuation': content_agent.CONTINUATION_PROMPT,
        'content.fill_gap': content_agent.FILL_GAP_PROMPT,
        'content.style_rewrite': content_agent.STYLE_REWRITE_PROMPT,
        'style.reference': content_agent.STYLE_REFERENCE_DEFAULT,
        'chapter.outline': chapter_agent.GENERATE_CHAPTER_OUTLINE_PROMPT,
        'chapter.batch_outline': chapter_agent.BATCH_CHAPTER_OUTLINE_PROMPT,
        'chapter.output_constraint': chapter_agent.OUTPUT_CONSTRAINT,
        'outline.main': outline_agent.GENERATE_OUTLINE_PROMPT_TEMPLATE,
        'outline.output_constraint': outline_agent.OUTPUT_CONSTRAINT,
        'setting.polish': outline_agent.SETTING_POLISH_PROMPT,
        'outline.polish': outline_agent.OUTLINE_POLISH_PROMPT,
        'short.outline': outline_agent.SHORT_OUTLINE_PROMPT,
        'short.polish': outline_agent.SHORT_POLISH_PROMPT,
        'short.segment': short_content_agent.SHORT_SEGMENT_PROMPT,
        'short.segment_final': short_content_agent.SHORT_FINAL_SEGMENT_PROMPT,
        'summary.chapter': summary_agent.GENERATE_SUMMARY_PROMPT,
        'summary.output_constraint': summary_agent.OUTPUT_CONSTRAINT,
        'volume.outline': volume_agent.GENERATE_VOLUME_OUTLINE_PROMPT,
        'volume.plan': volume_agent.VOLUME_PLAN_PROMPT,
        'volume.output_constraint': volume_agent.OUTPUT_CONSTRAINT,
        'foreshadow.extract': foreshadow_agent.EXTRACT_PROMPT,
        'modify.content': modify_agent.MODIFY_PROMPT,
        'compression.volume_summary': summary_compression.VOLUME_SUMMARY_PROMPT,
        'compression.event_extract': summary_compression.EVENT_EXTRACT_PROMPT,
        'character.extract': character_tracker.EXTRACT_PROMPT,
        'consistency.check': consistency_checker.CONSISTENCY_PROMPT,
        'consistency.fix': consistency_checker.FIX_PROMPT,
    }
    for key, const in mapping.items():
        assert skill_service.get_section(key) == const, key
    return len(mapping)


def test_initial_version_and_equivalence(app, client):
    body = _payload(client.get('/api/skills'))
    items = body['data']
    assert len(items) == 1
    assert items[0]['is_default'] is True
    assert items[0]['status'] == 'active'
    assert items[0]['section_count'] == 29

    with app.app_context():
        assert _all_keys_equivalent() == 29


def test_create_edit_activate_protection_and_diff(client):
    initial = _payload(client.get('/api/skills'))['data'][0]
    initial_id = initial['id']

    # 复制新建 draft 并覆盖一个 section
    body = _payload(client.post('/api/skills', json={
        'name': '实验版本',
        'base_version_id': initial_id,
        'sections': {'content.first_segment': '实验版首段提示词 {chapter_number}'},
    }))
    assert body['code'] == 200
    draft_id = body['data']['id']
    assert body['data']['status'] == 'draft'

    # active 版本不可直接编辑
    resp = client.put(f'/api/skills/{initial_id}', json={'sections': {'content.first_segment': 'x'}})
    assert resp.status_code == 400
    assert _payload(resp)['code'] == 400

    # draft 可编辑
    body = _payload(client.put(f'/api/skills/{draft_id}', json={
        'sections': {'content.continuation': '草稿续写规则'},
    }))
    assert body['code'] == 200

    # 对比差异
    body = _payload(client.get(f'/api/skills/{initial_id}/diff?with={draft_id}'))
    assert body['data']['has_diff'] is True
    keys = {d['key'] for d in body['data']['diffs']}
    assert 'content.first_segment' in keys

    # 激活后 get_section 生效，原 active 降级
    body = _payload(client.post(f'/api/skills/{draft_id}/activate'))
    assert body['code'] == 200
    with client.application.app_context():
        from services import skill_service
        assert skill_service.get_section('content.first_segment').startswith('实验版首段提示词')
        assert SkillVersion.query.get(initial_id).status == 'archived'

    # active 不可删除
    resp = client.delete(f'/api/skills/{draft_id}')
    assert resp.status_code == 400

    # 切换回默认版本（回滚）
    body = _payload(client.post(f'/api/skills/{initial_id}/activate'))
    assert body['code'] == 200
    with client.application.app_context():
        from services import skill_service
        assert _all_keys_equivalent() == 29


def test_export_import_roundtrip(client):
    active = _payload(client.get('/api/skills'))['data'][0]
    export = _payload(client.get(f"/api/skills/{active['id']}/export"))
    markdown = export['data']['markdown']
    assert 'skill-section-start:content.first_segment' in markdown

    imported = _payload(client.post('/api/skills/import', json={'markdown': markdown}))
    assert imported['code'] == 200
    new_id = imported['data']['id']

    origin = _payload(client.get(f"/api/skills/{active['id']}"))['data']['sections']
    copy = _payload(client.get(f'/api/skills/{new_id}'))['data']['sections']
    assert origin == copy

    # 非激活的新版本可删除
    deleted = _payload(client.delete(f'/api/skills/{new_id}'))
    assert deleted['code'] == 200


def test_generate_records_feedback(client, sample, monkeypatch):
    """正文生成成功后写入 action=generate 反馈（含版本/片段/字数/耗时/告警）"""
    from agents import content_agent
    from services import character_tracker, summary_compression

    segment = ('少年抬头看向山门，雨丝顺着剑锋滑落。' * 120)[:2200]
    monkeypatch.setattr(content_agent, '_call_raw',
                        lambda prompt, model, use_remote=False, timeout=900: segment)
    monkeypatch.setattr(content_agent, 'call_ollama', lambda **kw: '章末悬念：山门外传来脚步声。')
    monkeypatch.setattr(character_tracker, 'call_ollama', lambda **kw: {'characters': []})
    monkeypatch.setattr(summary_compression, 'call_ollama',
                        lambda **kw: {'events': [], 'title': '', 'event': ''})

    body = _payload(client.post(f"/api/chapters/{sample['chapter2_id']}/generate-content",
                                json={'model': 'fake'}))
    assert body['code'] == 200

    logs = _payload(client.get('/api/skills/feedback?action=generate&limit=20'))
    assert logs['data']['total'] >= 1
    gen = next(i for i in logs['data']['items'] if i['section_key'] == 'content.first_segment')
    assert gen['section_key'] == 'content.first_segment'
    assert gen['skill_version_id'] is not None
    assert gen['word_count'] > 0
    assert gen['duration_ms'] >= 0
    assert gen['chapter_id'] == sample['chapter2_id']
    assert isinstance(json.loads(gen['self_check_warnings']), list)


def test_feedback_collect_and_tag(app, client, sample, monkeypatch):
    from agents import modify_agent, foreshadow_agent

    monkeypatch.setattr(modify_agent, 'call_ollama', lambda **kw: {
        'content': '改写后的正文' * 20,
        'change_summary': '加强节奏',
        'affected_elements': ['角色状态'],
    })
    monkeypatch.setattr(foreshadow_agent, 'call_ollama', lambda **kw: {'foreshadowings': []})

    # 用户重写 → rewrite 反馈
    body = _payload(client.post(f"/api/chapters/{sample['chapter1_id']}/modify", json={
        'model': 'fake', 'instruction': '写得更紧张',
    }))
    assert body['code'] == 200

    # 回滚 → rollback 反馈
    with app.app_context():
        from models.novel import Chapter
        from utils.version_manager import save_version
        ch = Chapter.query.get(sample['chapter1_id'])
        save_version(ch, operation='manual')
        version_id = ch.versions[0].id if hasattr(ch, 'versions') else None
        if version_id is None:
            from models.novel import ChapterVersion
            version_id = ChapterVersion.query.filter_by(chapter_id=ch.id).first().id

    body = _payload(client.post(f"/api/chapters/{sample['chapter1_id']}/restore",
                                json={'version_id': version_id}))
    assert body['code'] == 200

    logs = _payload(client.get('/api/skills/feedback?limit=50'))
    actions = {item['action'] for item in logs['data']['items']}
    assert 'rewrite' in actions
    assert 'rollback' in actions

    rewrite = next(i for i in logs['data']['items'] if i['action'] == 'rewrite')
    assert rewrite['section_key'] == 'modify.content'
    assert rewrite['novel_id'] == sample['novel_id']
    assert rewrite['chapter_id'] == sample['chapter1_id']
    assert rewrite['word_count'] > 0
    assert rewrite['skill_version_id'] is not None

    stats = _payload(client.get('/api/skills/feedback/stats'))
    assert stats['data']['total_logs'] >= 2
    assert any(item['rewrite'] >= 1 for item in stats['data']['items'])

    # 打标签
    body = _payload(client.put(f"/api/skills/feedback/{rewrite['id']}", json={
        'feedback_label': '写得好',
    }))
    assert body['code'] == 200
    assert body['data']['feedback_label'] == '写得好'

    resp = client.put(f"/api/skills/feedback/{rewrite['id']}", json={'feedback_label': '不存在的标签'})
    assert resp.status_code == 400