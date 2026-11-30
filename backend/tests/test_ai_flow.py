import json
import time

import pytest

from config import db


OUTLINE_RESULT = {
    'main_plot': '主角从小城崛起，最终踏破天门。',
    'volumes': [{
        'volume_number': 1, 'title': '第一卷 初入宗门',
        'start_chapter': 1, 'end_chapter': 2,
        'core_event': '拜入宗门', 'main_enemy': '外门大师兄',
        'summary': '主角进入宗门并站稳脚跟。'
    }],
    'character_growth': [{'stage': 1, 'description': '觉醒灵根'}],
    'key_nodes': [{'node_number': 1, 'description': '测灵大典'}],
}

VOLUME_RESULT = {
    'title': '第一卷 初入宗门',
    'core_conflict': '外门弟子与主角的生存竞争',
    'main_enemy': '外门大师兄',
    'key_events': ['测灵', '入门试炼'],
    'start_chapter': 1,
    'end_chapter': 2,
    'protagonist_change': '获得第一份修炼资源',
    'cliffhanger': '大师兄盯上了主角的玉佩',
}

CHAPTER_RESULT = {
    'title': '第一章 测灵大典',
    'core_event': '主角测出废灵根却被神秘老者看中',
    'characters_involved': ['主角', '老者'],
    'key_dialogue_or_action': '“此子，我要了。”',
    'emotional_tone': '压抑后转折',
    'cliffhanger': '老者说出主角身世的一半',
    'estimated_words': 2500,
}

SUMMARY_RESULT = {
    'detailed_summary': '详细摘要内容',
    'medium_summary': '中等摘要内容',
    'condensed_summary': '一句话摘要',
}

MODIFY_RESULT = {
    'content': '修改后的正文内容' * 100,
    'change_summary': '加强了冲突',
    'affected_elements': ['角色状态'],
}

FORESHADOW_RESULT = {
    'foreshadowings': [
        {'description': '老者提到主角身世', 'importance': 'critical'},
    ]
}


def _long_text(n=2200):
    return ('少年抬头看向山门，雨丝顺着剑锋滑落。' * (n // 20 + 1))[:n]


@pytest.fixture()
def fake_ai(monkeypatch):
    """把所有 AI 调用替换为确定性桩，验证业务编排而非模型质量。"""
    from agents import (outline_agent, volume_agent, chapter_agent,
                        summary_agent, content_agent, modify_agent, foreshadow_agent)
    from services import character_tracker, summary_compression, consistency_checker

    monkeypatch.setattr(outline_agent, 'call_ollama', lambda **kw: dict(OUTLINE_RESULT))
    monkeypatch.setattr(volume_agent, 'call_ollama', lambda **kw: dict(VOLUME_RESULT))
    monkeypatch.setattr(chapter_agent, 'call_ollama', lambda **kw: dict(CHAPTER_RESULT))
    monkeypatch.setattr(summary_agent, 'call_ollama', lambda **kw: dict(SUMMARY_RESULT))
    monkeypatch.setattr(modify_agent, 'call_ollama', lambda **kw: dict(MODIFY_RESULT))
    monkeypatch.setattr(foreshadow_agent, 'call_ollama', lambda **kw: json.loads(
        json.dumps(FORESHADOW_RESULT)))
    monkeypatch.setattr(content_agent, 'call_ollama', lambda **kw: '章末悬念：山门外传来脚步声。')
    monkeypatch.setattr(content_agent, '_call_raw', lambda prompt, model, timeout=300, use_remote=False: _long_text())
    monkeypatch.setattr(character_tracker, 'call_ollama', lambda **kw: {'characters': []})
    monkeypatch.setattr(summary_compression, 'call_ollama', lambda **kw: {
        'summary': '卷摘要', 'key_events': [], 'character_arcs': {},
    })
    monkeypatch.setattr(consistency_checker, 'call_ollama',
                        lambda **kw: {'has_issues': False, 'issues': []})
    return True


def _payload(resp):
    return json.loads(resp.data.decode('utf-8'))


def test_full_writing_chain(client, fake_ai):
    # 1. 建书
    nid = _payload(client.post('/api/novels', json={
        'title': '测试长篇', 'setting': '修仙世界'
    }))['data']['id']

    # 2. 总纲
    body = _payload(client.post(f'/api/novels/{nid}/generate-outline', json={'model': 'fake'}))
    assert body['code'] == 200
    assert body['data']['main_plot']
    assert _payload(client.get(f'/api/novels/{nid}'))['data']['outline'] == OUTLINE_RESULT['main_plot']

    # 3. 卷纲
    body = _payload(client.post(
        f'/api/volumes/novels/{nid}/volumes/1/generate-outline', json={'model': 'fake'}))
    assert body['code'] == 200
    volumes = _payload(client.get(f'/api/volumes/novels/{nid}/volumes'))['data']
    assert len(volumes) == 1
    vid = volumes[0]['id']
    assert VOLUME_RESULT['core_conflict'] in volumes[0]['summary']
    assert '测灵' in volumes[0]['summary']
    assert volumes[0]['planned_chapters'] == 2

    # 4. 确认卷纲后生成章纲
    assert _payload(client.put(f'/api/volumes/{vid}/confirm'))['code'] == 200
    body = _payload(client.post(
        f'/api/chapters/volumes/{vid}/chapters/1/generate-outline', json={'model': 'fake'}))
    assert body['code'] == 200

    chapters = _payload(client.get(f'/api/chapters/volumes/{vid}/chapters'))['data']['items']
    assert len(chapters) == 1
    ch_id = chapters[0]['id']
    assert chapters[0]['status'] == 'outline'

    # 5. 正文
    body = _payload(client.post(f'/api/chapters/{ch_id}/generate-content', json={'model': 'fake'}))
    assert body['code'] == 200
    assert body['data']['word_count'] > 1000

    chapter = _payload(client.get(f'/api/chapters/{ch_id}'))['data']
    assert chapter['status'] == 'completed'
    assert chapter['content']
    assert chapter['cliffhanger']
    assert body['data']['postprocess_summary']['foreshadows'] >= 1
    assert 'summary_saved' in body['data']['postprocess_summary']

    # 6. 摘要（三种都落库）
    body = _payload(client.post(f'/api/chapters/{ch_id}/generate-summary', json={'model': 'fake'}))
    assert body['code'] == 200
    chapter = _payload(client.get(f'/api/chapters/{ch_id}'))['data']
    assert chapter['detailed_summary'] == SUMMARY_RESULT['detailed_summary']
    assert chapter['medium_summary'] == SUMMARY_RESULT['medium_summary']
    assert chapter['condensed_summary'] == SUMMARY_RESULT['condensed_summary']

    # 7. 卷摘要
    assert _payload(client.post(f'/api/volumes/{vid}/compress-summary',
                                json={'model': 'fake'}))['code'] == 200

    # 8. 目录与下载
    toc = _payload(client.get(f'/api/chapters/novels/{nid}/toc'))['data']
    assert toc[0]['chapters'][0]['chapter_id'] == ch_id
    download = client.get(f'/api/novels/{nid}/download')
    assert download.status_code == 200
    assert '少年抬头' in download.data.decode('utf-8')


def test_modify_saves_version_and_extracts_foreshadow(client, fake_ai, sample):
    ch_id = sample['chapter1_id']
    body = _payload(client.post(f'/api/chapters/{ch_id}/modify',
                                json={'model': 'fake', 'instruction': '加强冲突'}))
    assert body['code'] == 200

    versions = _payload(client.get(f'/api/chapters/{ch_id}/versions'))['data']
    assert len(versions) == 1
    version_id = versions[0]['id']

    # 版本可回滚
    body = _payload(client.post(f'/api/chapters/{ch_id}/restore',
                                json={'version_id': version_id}))
    assert body['code'] == 200

    # 伏笔已提取
    stats = _payload(client.get(f'/api/foreshadows/novels/{sample["novel_id"]}/foreshadows/stats'))['data']
    assert stats['total'] >= 1
    listing = _payload(
        client.get(f'/api/foreshadows/novels/{sample["novel_id"]}/foreshadows'))['data']
    assert listing['items'][0]['description'] == '老者提到主角身世'


def test_foreshadow_update_and_reminders(client, fake_ai, sample):
    from models.novel import Foreshadowing
    fs = Foreshadowing(
        novel_id=sample['novel_id'], chapter_id=sample['chapter1_id'],
        buried_chapter_number=1, description='未回收的坑', importance='critical',
        status='pending')
    db.session.add(fs)
    db.session.commit()

    body = _payload(client.put(f'/api/foreshadows/foreshadows/{fs.id}',
                               json={'status': 'filled', 'resolved_chapter_number': 2}))
    assert body['code'] == 200
    assert body['data']['status'] == 'filled'

    reminders = _payload(client.get(
        f'/api/foreshadows/novels/{sample["novel_id"]}/foreshadows/reminders'))['data']
    assert isinstance(reminders, list)


def test_impact_analysis_and_consistency(client, fake_ai, sample):
    body = _payload(client.get(
        f'/api/chapters/{sample["chapter1_id"]}/impact-analysis?type=delete'))
    assert body['code'] == 200
    assert 'can_safely_delete' in body['data']

    body = _payload(client.post(
        f'/api/chapters/{sample["chapter1_id"]}/check-consistency', json={'model': 'fake'}))
    assert body['code'] == 200


def test_content_survives_postprocess_failure_without_raw_error(client, fake_ai, monkeypatch, sample):
    """后处理异常不得拖垮已保存正文，也不得把数据库堆栈返回给用户。"""
    from agents import summary_agent
    from models.novel import Chapter

    def fail_summary(*args, **kwargs):
        raise RuntimeError('Session rolled back; DataError 1406; traceback must stay private')

    monkeypatch.setattr(summary_agent, 'generate_summary', fail_summary)
    response = client.post(
        f'/api/chapters/{sample["chapter2_id"]}/generate-content', json={'model': 'fake'})
    body = _payload(response)

    assert response.status_code == 200
    assert body['code'] == 200
    assert '章节摘要未自动整理' in ''.join(body['data']['postprocess_warnings'])
    raw = response.data.decode('utf-8')
    assert 'Session rolled back' not in raw
    assert 'DataError' not in raw
    assert 'traceback' not in raw

    chapter = Chapter.query.get(sample['chapter2_id'])
    assert chapter.status == 'completed'
    assert chapter.content


def test_content_target_length_and_style_check(client, fake_ai, monkeypatch, sample):
    """全章应控制在约 2500 字，并返回 AI 腔检测结果。"""
    from agents import content_agent

    monkeypatch.setattr(
        content_agent, '_call_raw',
        lambda prompt, model, timeout=300, use_remote=False: '然而他抬起头。' + '雨声渐急。' * 200)

    body = _payload(client.post(
        f'/api/chapters/{sample["chapter2_id"]}/generate-content', json={'model': 'fake'}))
    assert body['code'] == 200

    data = body['data']
    assert data['target_chars'] == 2500
    assert 2000 <= data['word_count'] <= 4500, data['word_count']
    assert data['segments'] <= 4

    issues = [w['issue'] for w in data['style_warnings']]
    assert any('然而' in issue for issue in issues), issues


def test_content_uses_volume_route_and_forbids_early_resolution(client, fake_ai, monkeypatch, sample):
    """十五章的大事件在第一章只能启动，且提示词必须携带整卷路线。"""
    from agents import content_agent
    from models.novel import Volume

    volume = Volume.query.get(sample['volume_id'])
    volume.planned_chapters = 15
    db.session.commit()
    prompts = []

    def generate(prompt, model, timeout=300, use_remote=False):
        prompts.append(prompt)
        return _long_text(3000)

    monkeypatch.setattr(content_agent, '_call_raw', generate)
    body = _payload(client.post(
        f'/api/chapters/{sample["chapter1_id"]}/generate-content', json={'model': 'fake'}))
    assert body['code'] == 200
    first_prompt = prompts[0]
    assert '当前是第1/15章' in first_prompt
    assert '不得解决本卷核心大事件' in first_prompt
    assert '本卷完整章节路线' in first_prompt
    assert '第2章 第二章' in first_prompt


def test_short_summary_style_sentences_are_rewritten(client, fake_ai, monkeypatch):
    """用户指出的短句也必须进入定点重写，不再因不足60字被跳过。"""
    from agents import content_agent

    original = ('走廊里的灯光忽明忽暗，偶尔传来几声奇怪的摩擦声。\n\n'
                '张涵握紧了拳头，感受着体内那股刚刚平息却又开始重新涌动的力量。他知道，这只是第一步。\n\n'
                '真正的挑战才刚刚开始。')

    calls = []

    def rewrite(**kwargs):
        prompt = kwargs['prompt']
        calls.append(prompt)
        paragraph = prompt.split('【原段落】', 1)[-1].strip()
        if paragraph == '真正的挑战才刚刚开始。':
            return '张涵回头，门牌变成了他的生日。'
        return '张涵按住冰冷门把，门外的摩擦声停了，门牌却慢慢变成了他的生日。'

    monkeypatch.setattr(content_agent, 'call_ollama', rewrite)
    rewritten, count = content_agent._rewrite_ai_style(original, 'fake')
    assert count == 2, {'calls': len(calls), 'rewritten': rewritten}
    assert '这只是第一步' not in rewritten
    assert '真正的挑战才刚刚开始' not in rewritten
    assert '门牌' in rewritten


def test_content_fill_gap_when_model_refuses(client, fake_ai, monkeypatch, sample):
    """模型提前收尾时应改为补写新场景，而不是直接停在全章不足的状态。"""
    from agents import content_agent

    calls = {'n': 0}

    def staged(prompt, model, timeout=300, use_remote=False):
        calls['n'] += 1
        if calls['n'] == 1:
            return '夜雨落在车顶。' * 134          # 约 1608 字
        if calls['n'] == 2:
            return '他停下。'                       # 过短，触发补写
        return '新场景里，广播再次响起。' * 100     # 约 1200 字

    monkeypatch.setattr(content_agent, '_call_raw', staged)

    body = _payload(client.post(
        f'/api/chapters/{sample["chapter2_id"]}/generate-content', json={'model': 'fake'}))
    assert body['code'] == 200

    data = body['data']
    assert data['model_calls'] >= 3
    assert data['segments'] >= 2
    assert data['word_count'] >= 2000, data['word_count']


def test_volume_plan_creates_editable_drafts_without_overwriting(client, fake_ai, monkeypatch, sample):
    from agents import volume_agent

    planned = [{
        'volume_number': i,
        'title': f'大事件{i}',
        'core_event': f'第{i}卷大事件直到卷末才解决',
        'main_enemy': '旧楼规则',
        'key_events': [f'小事件{i}-1', f'小事件{i}-2'],
        'planned_chapters': 15 if i == 2 else 8,
        'protagonist_change': '张涵学会核对门牌',
        'cliffhanger': '下一层传来敲门声',
    } for i in range(1, 4)]
    monkeypatch.setattr(volume_agent, 'call_ollama', lambda **kw: {'volumes': planned})

    response = client.post(f"/api/volumes/novels/{sample['novel_id']}/plan", json={
        'target_count': 3, 'model': 'fake',
    })
    body = _payload(response)
    assert body['code'] == 200
    assert body['data']['created_count'] == 2
    assert body['data']['skipped_count'] == 1

    volumes = _payload(client.get(f"/api/volumes/novels/{sample['novel_id']}/volumes"))['data']
    assert len(volumes) == 3
    assert volumes[0]['summary'] == '卷纲'
    second = volumes[1]
    assert second['status'] == 'draft'
    assert second['planned_chapters'] == 15
    assert second['outline_data']['main_enemy'] == '旧楼规则'
    assert '小事件2-1' in second['summary']

    confirmed = _payload(client.put(f"/api/volumes/{second['id']}/confirm"))
    assert confirmed['code'] == 200
    assert confirmed['data']['status'] == 'confirmed'

    unchanged = _payload(client.put(f"/api/volumes/{second['id']}", json={
        'title': second['title'], 'summary': second['summary'],
        'planned_chapters': second['planned_chapters'],
    }))
    assert unchanged['code'] == 200
    assert unchanged['data']['status'] == 'confirmed'

    changed = _payload(client.put(f"/api/volumes/{second['id']}", json={
        'summary': '人工调整后的大事件卷纲', 'planned_chapters': 18,
    }))
    assert changed['code'] == 200
    refreshed = _payload(client.get(f"/api/volumes/{second['id']}"))['data']
    assert refreshed['status'] == 'draft'
    assert refreshed['planned_chapters'] == 18


def test_volume_plan_rejects_duplicate_events_without_saving(client, fake_ai, monkeypatch, sample):
    """模型用重复大事件凑卷数时整批拒绝，不能留下半份低质量规划。"""
    from agents import volume_agent

    planned = [
        {'title': '旧楼异变', 'core_event': '张涵查明旧楼午夜重置的规则'},
        {'title': '门后追兵', 'core_event': '张涵摆脱追逐并找到失踪者'},
        {'title': '重复凑数', 'core_event': '张涵摆脱追逐并找到失踪者'},
    ]
    monkeypatch.setattr(volume_agent, 'call_ollama', lambda **kw: {'volumes': planned})

    response = client.post(f"/api/volumes/novels/{sample['novel_id']}/plan", json={
        'target_count': 3, 'model': 'fake',
    })
    body = _payload(response)
    assert body['code'] == 400
    assert '第2卷与第3卷的核心大事件重复' in body['msg']
    assert '未保存新卷' in body['msg']
    volumes = _payload(client.get(f"/api/volumes/novels/{sample['novel_id']}/volumes"))['data']
    assert len(volumes) == 1


def test_batch_chapter_outlines_require_confirmation_and_protect_content(client, fake_ai, monkeypatch, sample):
    """整卷路线一次规划 15 章；已有正文永不覆盖，章纲仅在允许时更新。"""
    from agents import chapter_agent
    from models.novel import Chapter, Volume

    planned = [{
        'chapter_number': i,
        'title': f'第{i}章 路线节点',
        'core_event': f'第{i}章只推进旧楼事件的一个阶段',
        'characters_involved': ['张涵'],
        'key_dialogue_or_action': f'张涵核对第{i}条规则',
        'emotional_tone': '逐步紧张',
        'cliffhanger': f'第{i}扇门后传来敲击声',
        'estimated_words': 3000,
    } for i in range(1, 16)]
    prompts = []

    def fake_batch(**kwargs):
        prompts.append(kwargs['prompt'])
        return {'chapters': json.loads(json.dumps(planned))}

    monkeypatch.setattr(chapter_agent, 'call_ollama', fake_batch)
    vid = sample['volume_id']

    rejected = _payload(client.post(
        f'/api/chapters/volumes/{vid}/generate-outlines',
        json={'model': 'fake', 'chapter_count': 15}))
    assert rejected['code'] == 400
    assert '确认' in rejected['msg']

    assert _payload(client.put(f'/api/volumes/{vid}/confirm'))['code'] == 200
    body = _payload(client.post(
        f'/api/chapters/volumes/{vid}/generate-outlines',
        json={'model': 'fake', 'chapter_count': 15}))
    assert body['code'] == 200, body
    assert body['data']['created_count'] == 13
    assert body['data']['updated_count'] == 0
    assert body['data']['skipped_count'] == 2
    assert body['data']['total_chapters'] == 15
    assert body['data']['is_complete_plan'] is True
    assert len(body['data']['items']) == 13
    assert '总纲内容' in prompts[-1]

    first = Chapter.query.get(sample['chapter1_id'])
    second = Chapter.query.get(sample['chapter2_id'])
    assert first.content == '第一段。\n\n第二段。'
    assert first.outline == '章纲1'
    assert second.outline == '章纲2'
    assert Chapter.query.filter_by(volume_id=vid).count() == 15
    assert Volume.query.get(vid).status == 'chapters_ready'

    overwritten = _payload(client.post(
        f'/api/chapters/volumes/{vid}/generate-outlines',
        json={'model': 'fake', 'chapter_count': 15, 'overwrite': True}))
    assert overwritten['code'] == 200
    assert overwritten['data']['updated_count'] == 14
    assert overwritten['data']['skipped_count'] == 1
    assert Chapter.query.get(sample['chapter1_id']).outline == '章纲1'
    assert '第2章只推进旧楼事件的一个阶段' in Chapter.query.get(sample['chapter2_id']).outline


def test_pipeline_runs_to_completion(client, fake_ai, monkeypatch, sample):
    """流水线后台线程必须能拿到 app 上下文并跑完。"""
    from services import pipeline_service
    from models.novel import GenerationTask, Volume

    called = {'chapter_outline': 0, 'content': 0, 'summary': 0}

    def fake_volume_outline(novel_id, volume_number, model):
        vol = Volume(novel_id=novel_id, volume_number=volume_number,
                     title='流水线卷', summary='卷摘要')
        db.session.add(vol)
        db.session.commit()
        return {'start_chapter': 1, 'end_chapter': 2, 'title': '流水线卷'}

    def fake_chapter_outline(volume_id, chapter_number, model):
        from models.novel import Chapter
        called['chapter_outline'] += 1
        ch = Chapter.query.filter_by(volume_id=volume_id,
                                    chapter_number=chapter_number).first()
        if not ch:
            ch = Chapter(volume_id=volume_id, chapter_number=chapter_number,
                         title=f'第{chapter_number}章', status='outline')
            db.session.add(ch)
        ch.status = 'outline'
        db.session.commit()
        return {'core_event': f'第{chapter_number}章事件'}

    def fake_content(chapter_id, model):
        from models.novel import Chapter
        called['content'] += 1
        ch = Chapter.query.get(chapter_id)
        ch.content = 'x' * 3000
        ch.status = 'completed'
        db.session.commit()
        return {'content': ch.content}

    def fake_summary(chapter_id, model):
        from models.novel import Chapter
        called['summary'] += 1
        ch = Chapter.query.get(chapter_id)
        ch.detailed_summary = '摘要'
        db.session.commit()
        return {'detailed_summary': '摘要'}

    monkeypatch.setattr(pipeline_service, 'generate_volume_outline', fake_volume_outline)
    monkeypatch.setattr(pipeline_service, 'generate_chapter_outline', fake_chapter_outline)
    monkeypatch.setattr(pipeline_service, 'generate_content', fake_content)
    monkeypatch.setattr(pipeline_service, 'generate_summary', fake_summary)
    monkeypatch.setattr(pipeline_service, 'generate_volume_summary',
                        lambda volume_id, model: None)

    nid = sample['novel_id']
    body = _payload(client.post('/api/pipeline/pipelines/start-volume', json={
        'novel_id': nid, 'volume_number': 2, 'model': 'fake', 'auto_continue': True
    }))
    assert body['code'] == 200
    task_id = body['data']['task_id']

    status = None
    for _ in range(100):
        status = _payload(client.get(f'/api/pipeline/pipelines/{task_id}'))['data']
        if status['status'] in ('completed', 'failed'):
            break
        time.sleep(0.1)

    assert status['status'] == 'completed', status
    assert status['progress'] == 100
    assert status['current_step'] == 'summary'
    assert called['chapter_outline'] == 2
    assert called['content'] == 2
    assert called['summary'] == 2

    task = GenerationTask.query.get(task_id)
    assert task.status == 'completed'


def test_pipeline_pause_and_resume(client, fake_ai, monkeypatch, sample):
    """auto_continue=false 时应在阶段边界暂停，resume 后继续到完成。"""
    from services import pipeline_service
    from models.novel import Volume

    def fake_volume_outline(novel_id, volume_number, model):
        vol = Volume(novel_id=novel_id, volume_number=volume_number,
                     title='暂停卷', summary='卷摘要')
        db.session.add(vol)
        db.session.commit()
        return {'start_chapter': 1, 'end_chapter': 1, 'title': '暂停卷'}

    def fake_chapter_outline(volume_id, chapter_number, model):
        from models.novel import Chapter
        ch = Chapter.query.filter_by(volume_id=volume_id,
                                    chapter_number=chapter_number).first()
        if not ch:
            ch = Chapter(volume_id=volume_id, chapter_number=chapter_number,
                         title='章', status='outline')
            db.session.add(ch)
            db.session.commit()
        return {'core_event': '事件'}

    def fake_content(chapter_id, model):
        from models.novel import Chapter
        ch = Chapter.query.get(chapter_id)
        ch.content = 'x' * 100
        ch.status = 'completed'
        db.session.commit()
        return {'content': ch.content}

    monkeypatch.setattr(pipeline_service, 'generate_volume_outline', fake_volume_outline)
    monkeypatch.setattr(pipeline_service, 'generate_chapter_outline', fake_chapter_outline)
    monkeypatch.setattr(pipeline_service, 'generate_content', fake_content)
    monkeypatch.setattr(pipeline_service, 'generate_summary',
                        lambda chapter_id, model: {'detailed_summary': 's'})
    monkeypatch.setattr(pipeline_service, 'generate_volume_summary',
                        lambda volume_id, model: None)

    body = _payload(client.post('/api/pipeline/pipelines/start-volume', json={
        'novel_id': sample['novel_id'], 'volume_number': 3, 'model': 'fake',
        'auto_continue': False
    }))
    task_id = body['data']['task_id']

    status = None
    for _ in range(50):
        status = _payload(client.get(f'/api/pipeline/pipelines/{task_id}'))['data']
        if status['status'] == 'paused':
            break
        time.sleep(0.1)
    assert status['status'] == 'paused', status
    assert status['current_step'] == 'outline'

    assert _payload(client.post(f'/api/pipeline/pipelines/{task_id}/resume'))['code'] == 200

    for _ in range(100):
        status = _payload(client.get(f'/api/pipeline/pipelines/{task_id}'))['data']
        if status['status'] in ('completed', 'failed'):
            break
        time.sleep(0.1)
    assert status['status'] == 'completed', status


def test_pipeline_pause_state_machine(client, fake_ai, sample):
    from models.novel import GenerationTask
    task = GenerationTask(novel_id=sample['novel_id'], task_type='volume',
                          status='completed', current_step='summary',
                          progress=100, model='fake')
    db.session.add(task)
    db.session.commit()

    body = _payload(client.post(f'/api/pipeline/pipelines/{task.id}/pause'))
    assert body['code'] == 400
    assert '无法暂停' in body['msg']

    body = _payload(client.post('/api/pipeline/pipelines/999999/resume'))
    assert body['code'] == 400