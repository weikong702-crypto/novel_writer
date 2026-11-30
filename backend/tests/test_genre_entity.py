import json

from config import db
from models.novel import Novel, Character, Item


def _payload(resp):
    return json.loads(resp.data.decode('utf-8'))


def test_genre_create_and_rules(client, app):
    body = _payload(client.post('/api/novels', json={
        'title': '题材测试书',
        'genre': 'kongbu',
        'sub_genres': ['xuanyi'],
        'custom_tags': ['规则怪谈'],
        'setting': '深夜的旧楼',
    }))
    assert body['code'] == 200
    novel_id = body['data']['id']

    detail = _payload(client.get(f'/api/novels/{novel_id}'))['data']
    assert detail['genre'] == 'kongbu'
    assert detail['genre_name'] == '恐怖'
    assert detail['sub_genre_names'] == ['悬疑']
    assert detail['custom_tags'] == ['规则怪谈']

    with app.app_context():
        from services.genre_service import build_genre_rules
        novel = Novel.query.get(novel_id)
        rules = build_genre_rules(novel)
        assert '主题材：恐怖' in rules
        assert '次题材：悬疑' in rules
        assert '以主题材为准' in rules

    # 自定义主题材允许（如“克苏鲁”）
    custom = _payload(client.post('/api/novels', json={'title': '克苏鲁书', 'genre': '克苏鲁'}))
    assert custom['code'] == 200
    custom_id = custom['data']['id']
    custom_detail = _payload(client.get(f'/api/novels/{custom_id}'))['data']
    assert custom_detail['genre'] == '克苏鲁'
    assert custom_detail['genre_name'] == '克苏鲁'
    with app.app_context():
        from services.genre_service import build_genre_rules
        assert '用户自定义题材' in build_genre_rules(Novel.query.get(custom_id))

    # 预设“同人”按名称输入时归一化为 key
    tongren = _payload(client.post('/api/novels', json={'title': '同人书', 'genre': '同人'}))
    assert tongren['code'] == 200
    tongren_detail = _payload(client.get(f"/api/novels/{tongren['data']['id']}"))['data']
    assert tongren_detail['genre'] == 'tongren'
    assert tongren_detail['genre_name'] == '同人'

    # 预设名自动归一化为 key
    normalized = _payload(client.post('/api/novels', json={'title': '归一化题材', 'genre': '玄幻'}))
    assert normalized['code'] == 200
    normalized_detail = _payload(client.get(f"/api/novels/{normalized['data']['id']}"))['data']
    assert normalized_detail['genre'] == 'xuanhuan'

    # 非法次题材仍被拒绝
    bad = _payload(client.post('/api/novels', json={
        'title': '坏次题材', 'genre': 'kongbu', 'sub_genres': ['not_exist'],
    }))
    assert bad['code'] != 200

    # 次题材与主题材重复被拒绝
    dup = _payload(client.post('/api/novels', json={
        'title': '重复题材', 'genre': 'kongbu', 'sub_genres': ['kongbu'],
    }))
    assert dup['code'] != 200


def test_character_entity_and_gender(app, client, sample):
    with app.app_context():
        human = Character(novel_id=sample['novel_id'], name='林峰', entity_type='human', gender='male')
        sword = Character(novel_id=sample['novel_id'], name='归墟剑', entity_type='spirit',
                          gender='female', gender_notes='剑灵可化形为女子')
        system = Character(novel_id=sample['novel_id'], name='天机系统', entity_type='system',
                           gender='none')
        db.session.add_all([human, sword, system])
        db.session.commit()
        sword_id, system_id = sword.id, system.id

    items = _payload(client.get(f"/api/characters/novels/{sample['novel_id']}/characters"))['data']['items']
    by_name = {c['name']: c for c in items}
    assert by_name['归墟剑']['entity_type_label'] == '器灵'
    assert by_name['归墟剑']['gender_label'] == '女'
    assert by_name['天机系统']['gender_label'] == '无性别'

    # 按类型筛选
    only_spirit = _payload(client.get(
        f"/api/characters/novels/{sample['novel_id']}/characters?entity_type=spirit"))['data']['items']
    assert [c['name'] for c in only_spirit] == ['归墟剑']

    # 更新性别说明与取值
    body = _payload(client.put(f'/api/characters/characters/{sword_id}', json={
        'gender': 'fluid', 'gender_notes': '可男可女，随剑主心境变化',
    }))
    assert body['code'] == 200

    bad = _payload(client.put(f'/api/characters/characters/{system_id}', json={'gender': 'robot'}))
    assert bad['code'] != 200


def test_item_spirit_gender(app, client, sample):
    with app.app_context():
        sword = Item(novel_id=sample['novel_id'], name='焚天剑', item_type='weapon', has_spirit=True,
                     spirit_name='焰儿', spirit_gender='female')
        normal = Item(novel_id=sample['novel_id'], name='普通铁剑', item_type='weapon', has_spirit=False)
        db.session.add_all([sword, normal])
        db.session.commit()
        sword_id, normal_id = sword.id, normal.id

    items = _payload(client.get(f"/api/characters/novels/{sample['novel_id']}/items"))['data']
    by_name = {i['name']: i for i in items}
    assert by_name['焚天剑']['has_spirit'] is True
    assert by_name['焚天剑']['spirit_gender_label'] == '女'
    assert by_name['普通铁剑']['has_spirit'] is False

    body = _payload(client.put(f'/api/characters/items/{normal_id}', json={
        'spirit_gender': 'none', 'has_spirit': True, 'spirit_name': '无名剑灵',
    }))
    assert body['code'] == 200

    bad = _payload(client.put(f'/api/characters/items/{sword_id}', json={'spirit_gender': 'invalid'}))
    assert bad['code'] != 200


def test_cast_setting_payload_and_rules(client, app, sample):
    body = _payload(client.put(f"/api/novels/{sample['novel_id']}", json={
        'protagonist': {
            'name': '林舟', 'gender': 'male', 'identity': '铁匠之子',
            'abilities': '能听见剑鸣', 'goal': '找回失踪的师父',
        },
        'key_characters': [
            {'name': '归墟', 'role': '器灵', 'gender': 'fluid', 'relation': '剑灵'},
        ],
    }))
    assert body['code'] == 200

    detail = _payload(client.get(f"/api/novels/{sample['novel_id']}"))['data']
    assert detail['protagonist']['name'] == '林舟'
    assert detail['key_characters'][0]['name'] == '归墟'

    with app.app_context():
        from services.cast_service import build_cast_rules
        rules = build_cast_rules(Novel.query.get(sample['novel_id']))
        assert '主角：' in rules and '林舟' in rules
        assert '重要人物1' in rules and '归墟' in rules
        assert '不得前后矛盾' in rules
        cards = Character.query.filter_by(novel_id=sample['novel_id']).all()
        assert {c.name for c in cards} == {'林舟', '归墟'}
        assert next(c for c in cards if c.name == '林舟').importance == 10


def test_cast_rename_and_polish_share_saved_context(client, app, sample, monkeypatch):
    with app.app_context():
        from models.novel import Volume, Chapter
        novel = Novel.query.get(sample['novel_id'])
        novel.protagonist_setting = json.dumps({'name': '旧主角'}, ensure_ascii=False)
        novel.setting = '旧主角住在旧楼'
        novel.outline = '旧主角最终离开旧楼'
        volume = Volume.query.get(sample['volume_id'])
        volume.summary = '旧主角调查旧楼'
        volume.outline_data = json.dumps({'core_event': '旧主角调查旧楼'}, ensure_ascii=False)
        Chapter.query.get(sample['chapter2_id']).outline = '旧主角检查门牌'
        db.session.add(Character(novel_id=novel.id, name='旧主角', importance=10))
        db.session.commit()

    saved = _payload(client.put(f"/api/novels/{sample['novel_id']}", json={
        'setting': '旧楼每到午夜会重写一层空间，逃离者必须遵守门牌规则。旧主角住在这里。',
        'outline': '旧主线草稿：旧主角最终离开旧楼',
        'protagonist': {'name': '张涵', 'gender': 'male', 'identity': '夜班保安'},
        'key_characters': [{'name': '归墟', 'role': '器灵', 'gender': 'female'}],
    }))
    assert saved['code'] == 200
    with app.app_context():
        from models.novel import Volume, Chapter
        cards = Character.query.filter_by(novel_id=sample['novel_id']).all()
        assert {c.name for c in cards} == {'张涵', '归墟'}
        assert next(c for c in cards if c.name == '张涵').background == '身份：夜班保安'
        novel = Novel.query.get(sample['novel_id'])
        assert '旧主角' not in novel.setting and '张涵住在这里' in novel.setting
        assert '旧主角' not in novel.outline and '张涵最终离开旧楼' in novel.outline
        volume = Volume.query.get(sample['volume_id'])
        assert volume.summary == '张涵调查旧楼'
        assert '张涵调查旧楼' in volume.outline_data
        assert Chapter.query.get(sample['chapter2_id']).outline == '张涵检查门牌'
        assert Chapter.query.get(sample['chapter1_id']).content == '第一段。\n\n第二段。'

    from agents import outline_agent
    captured = {}

    def fake_polish(**kwargs):
        captured.update(kwargs)
        return '调整后的总纲'

    monkeypatch.setattr(outline_agent, 'call_ollama', fake_polish)
    body = _payload(client.post(f"/api/novels/{sample['novel_id']}/polish", json={
        'target': 'outline', 'content': '张涵第一次进入旧楼。',
        'instruction': '只补充大事件之间的因果', 'model': 'fake',
    }))
    assert body['code'] == 200
    assert body['data']['content'] == '调整后的总纲'
    assert captured['temperature'] == 0
    prompt = captured['prompt']
    assert '张涵第一次进入旧楼' in prompt
    assert '旧楼每到午夜会重写一层空间' in prompt
    assert '本书主角姓名固定为「张涵」' in prompt
    assert '只补充大事件之间的因果' in prompt


def test_world_snapshot_readable(app, sample):
    with app.app_context():
        from models.novel import CharacterStateSnapshot
        from services.character_tracker import get_world_state_snapshot

        char = Character(novel_id=sample['novel_id'], name='林峰', alias='',
                         entity_type='human', gender='male', is_alive=True)
        db.session.add(char)
        db.session.commit()
        snap = CharacterStateSnapshot(
            character_id=char.id,
            chapter_id=sample['chapter1_id'],
            state=json.dumps({'injury': '左臂轻伤', 'notes': {'description': '警惕'}},
                             ensure_ascii=False),
            location='剑冢',
        )
        db.session.add(snap)
        db.session.add(Character(novel_id=sample['novel_id'], name='旧测试主角', is_alive=True))
        db.session.add(Character(novel_id=sample['novel_id'], name='张涵', is_alive=True))
        novel = Novel.query.get(sample['novel_id'])
        novel.protagonist_setting = json.dumps({'name': '张涵'}, ensure_ascii=False)
        db.session.commit()

        text = get_world_state_snapshot(sample['novel_id'])
        assert '- 林峰[' in text  # 空别名不再输出空括号
        assert '- 张涵[' in text  # 人工主角即使没有快照也保留
        assert '旧测试主角' not in text  # 无实际状态记录的旧卡不进入正文上下文
        assert '{' not in text and '}' not in text
        assert 'description' not in text and 'notes' not in text
        assert '状态：警惕' in text


def test_item_name_cleaning(app):
    with app.app_context():
        from services.character_tracker import clean_item_name
        assert clean_item_name('归墟剑（获得）') == '归墟剑'
        assert clean_item_name('地图（获得，源自靴子）') == '地图'
        assert clean_item_name('钥匙') == '钥匙'


def test_item_create_and_delete(client, sample):
    body = _payload(client.post(f"/api/characters/novels/{sample['novel_id']}/items", json={
        'name': '斩月刀',
        'item_type': 'weapon',
        'has_spirit': True,
        'spirit_name': '月魄',
        'spirit_gender': 'female',
        'description': '刀身泛银光',
    }))
    assert body['code'] == 200
    item_id = body['data']['id']
    assert body['data']['has_spirit'] is True
    assert body['data']['spirit_gender'] == 'female'

    bad_type = _payload(client.post(
        f"/api/characters/novels/{sample['novel_id']}/items",
        json={'name': '怪东西', 'item_type': 'nope'}))
    assert bad_type['code'] != 200

    no_name = _payload(client.post(f"/api/characters/novels/{sample['novel_id']}/items", json={}))
    assert no_name['code'] != 200

    deleted = _payload(client.delete(f'/api/characters/items/{item_id}'))
    assert deleted['code'] == 200
    remaining = _payload(client.get(f"/api/characters/novels/{sample['novel_id']}/items"))['data']
    assert '斩月刀' not in [i['name'] for i in remaining]
