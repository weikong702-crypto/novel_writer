import io
import json


def _payload(resp):
    return json.loads(resp.data.decode('utf-8'))


# ---------------- 小说 ----------------

def test_novel_crud(client):
    r = client.post('/api/novels', json={'title': '新书', 'outline': '大纲', 'setting': '古代'})
    body = _payload(r)
    assert r.status_code == 200
    assert body['code'] == 200
    novel_id = body['data']['id']

    r = client.get(f'/api/novels/{novel_id}')
    body = _payload(r)
    assert body['data']['outline'] == '大纲'
    assert body['data']['setting'] == '古代'

    r = client.put(f'/api/novels/{novel_id}', json={'title': '改名', 'outline': '新大纲'})
    assert _payload(r)['code'] == 200

    r = client.get(f'/api/novels/{novel_id}')
    assert _payload(r)['data']['title'] == '改名'
    assert _payload(r)['data']['outline'] == '新大纲'

    r = client.get('/api/novels')
    assert any(n['id'] == novel_id for n in _payload(r)['data'])

    r = client.delete(f'/api/novels/{novel_id}')
    assert _payload(r)['code'] == 200
    assert _payload(client.get(f'/api/novels/{novel_id}'))['code'] == 400


def test_novel_title_required(client):
    body = _payload(client.post('/api/novels', json={'title': '   '}))
    assert body['code'] == 400
    assert '标题' in body['msg']


def test_novel_missing_returns_400_not_404(client):
    body = _payload(client.get('/api/novels/999999'))
    assert body['code'] == 400
    assert body['msg'] == '小说不存在'


def test_novel_outline_routes(client, sample):
    nid = sample['novel_id']
    assert _payload(client.get(f'/api/novels/{nid}/outline'))['data']['outline'] == '总纲内容'

    body = _payload(client.put(f'/api/novels/{nid}/outline', json={'outline': '更新后的总纲'}))
    assert body['code'] == 200
    assert _payload(client.get(f'/api/novels/{nid}/outline'))['data']['outline'] == '更新后的总纲'


# ---------------- 卷 / 章 ----------------

def test_volume_and_chapter_create(client, sample):
    nid, vid = sample['novel_id'], sample['volume_id']

    body = _payload(client.post(f'/api/volumes/novels/{nid}/volumes', json={'title': '第二卷'}))
    assert body['code'] == 200
    new_vid = body['data']['id']

    body = _payload(client.post(f'/api/chapters/volumes/{new_vid}/chapters', json={'title': '第一章'}))
    assert body['code'] == 200
    assert body['data']['chapter_number'] == 1

    body = _payload(client.post(f'/api/chapters/volumes/{new_vid}/chapters', json={'title': '第二章'}))
    assert body['data']['chapter_number'] == 2

    chapters = _payload(client.get(f'/api/chapters/volumes/{new_vid}/chapters'))['data']['items']
    assert [c['chapter_number'] for c in chapters] == [1, 2]
    assert vid  # 保持引用


def test_read_chapter_contains_editor_fields_and_nav(client, sample):
    data = _payload(client.get(f'/api/chapters/{sample["chapter1_id"]}'))['data']
    assert data['content'].startswith('第一段')
    assert data['outline'] == '章纲1'
    assert data['status'] == 'completed'
    assert data['word_count'] > 0
    assert data['next_chapter_id'] == sample['chapter2_id']
    assert data['prev_chapter_id'] is None

    data2 = _payload(client.get(f'/api/chapters/{sample["chapter2_id"]}'))['data']
    assert data2['prev_chapter_id'] == sample['chapter1_id']
    assert data2['next_chapter_id'] is None


def test_read_chapter_by_number(client, sample):
    url = f'/api/chapters/volumes/{sample["volume_id"]}/chapters/1'
    data = _payload(client.get(url))['data']
    assert data['id'] == sample['chapter1_id']


def test_paginated_empty_and_normal(client, sample):
    body = _payload(client.get(f'/api/chapters/{sample["chapter2_id"]}/paginated'))
    assert body['data']['content'] == ''
    assert body['data']['total_paragraphs'] == 0
    assert body['data']['total_pages'] == 1

    body = _payload(client.get(f'/api/chapters/{sample["chapter1_id"]}/paginated?per_page=1'))
    assert body['data']['total_paragraphs'] == 2
    assert body['data']['total_pages'] == 2
    assert body['data']['has_next'] is True

    bad = _payload(client.get(f'/api/chapters/{sample["chapter1_id"]}/paginated?per_page=0'))
    assert bad['code'] == 400


def test_reorder_chapters(client, sample):
    cids = [sample['chapter1_id'], sample['chapter2_id']]
    body = _payload(client.put('/api/chapters/reorder',
                               json={'volume_id': sample['volume_id'], 'order': list(reversed(cids))}))
    assert body['code'] == 200

    ch1 = _payload(client.get(f'/api/chapters/{cids[0]}'))['data']
    assert ch1['chapter_number'] == 2

    bad = _payload(client.put('/api/chapters/reorder',
                              json={'volume_id': sample['volume_id'], 'order': [cids[0], cids[0]]}))
    assert bad['code'] == 400


def test_reading_progress(client, sample):
    nid = sample['novel_id']
    assert _payload(client.get(f'/api/chapters/novels/{nid}/reading-progress'))['data']['chapter_id'] is None

    body = _payload(client.put(f'/api/chapters/novels/{nid}/reading-progress',
                               json={'chapter_id': sample['chapter1_id'], 'paragraph_position': 3}))
    assert body['code'] == 200
    assert _payload(client.get(f'/api/chapters/novels/{nid}/reading-progress'))['data']['paragraph_position'] == 3

    bad = _payload(client.put(f'/api/chapters/novels/{nid}/reading-progress',
                              json={'chapter_id': sample['chapter1_id'], 'paragraph_position': -1}))
    assert bad['code'] == 400


def test_toc(client, sample):
    toc = _payload(client.get(f'/api/chapters/novels/{sample["novel_id"]}/toc'))['data']
    assert len(toc) == 1
    assert len(toc[0]['chapters']) == 2


def test_download_txt(client, sample):
    r = client.get(f'/api/novels/{sample["novel_id"]}/download')
    assert r.status_code == 200
    assert r.mimetype.startswith('text/plain')
    text = r.data.decode('utf-8')
    assert '测试小说' in text and '第一段' in text

    bad = _payload(client.get(f'/api/novels/{sample["novel_id"]}/download?volume_id=999999'))
    assert bad['code'] == 400


def test_delete_volume_cascades_chapters(app, client, sample):
    from models.novel import Chapter
    body = _payload(client.delete(f'/api/volumes/{sample["volume_id"]}'))
    assert body['code'] == 200
    assert Chapter.query.filter_by(volume_id=sample['volume_id']).count() == 0


def test_delete_novel_cascades_all(app, client, sample):
    from models.novel import Volume, Chapter
    nid = sample['novel_id']
    assert _payload(client.delete(f'/api/novels/{nid}'))['code'] == 200
    assert Volume.query.filter_by(novel_id=nid).count() == 0
    assert Chapter.query.count() == 0


def test_chapter_versions_requires_existing_chapter(client):
    assert _payload(client.get('/api/chapters/999999/versions'))['code'] == 400


def test_missing_json_body_is_not_500(client):
    r = client.post('/api/novels/1/generate-outline', data='', content_type='application/json')
    body = _payload(r)
    assert body['code'] == 400
    assert '模型' in body['msg']


def test_error_envelope_types(client):
    body = _payload(client.post('/api/pipeline/pipelines/start-volume', json={}))
    assert isinstance(body['code'], int)
    assert isinstance(body['msg'], str)
    assert body['code'] == 400
