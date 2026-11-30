import json
from datetime import datetime

import pytest

from services.trend_service import (
    CACHE_VERSION,
    SOURCES,
    _aggregate,
    _clean,
    _match_genre,
    _refresh_boundary,
    get_genre_trends,
    parse_douban,
    parse_fanqie,
    parse_jjwxc,
    refresh_if_due,
)

RANK_CALLS = sum(len(source['ranks']) for source in SOURCES)

JJWXC_HTML = """
<table>
<tr bgcolor="#9FD59E">
  <td width="254">&nbsp;《<a href="onebook.php?novelid=489425">[SD同人]南海真夏</a>》</td>
  <td width="120" align="center">言情-近代现代 </td>
  <td width="80" align="center">连载</td>
</tr>
<tr>
  <td width="254">&nbsp;《<a href="onebook.php?novelid=377661">歧路</a>》</td>
  <td width="120" align="center">纯爱-架空历史 </td>
  <td width="80" align="center">完结</td>
</tr>
<tr>
  <td width="254">&nbsp;《<a href="onebook.php?novelid=1">缺类型的书</a>》</td>
  <td width="120" align="center">连载</td>
</tr>
</table>
"""

FANQIE_HTML = """
<html><body><script>
window.__INITIAL_STATE__={"rank":{"book_list":[{"bookName":"伪穿古，朝武皆素材","category":""}],
"rankCategoryTypeList":{"male":[{"id":"1141","name":"西方奇幻"},{"id":"1140","name":"东方仙侠"},
{"id":"8","name":"科幻末世"}],"female":[{"id":"1139","name":"古风世情"}]}}}
</script></body></html>
"""

DOUBAN_HTML = """
<ul>
<li class="media clearfix">
  <div class="media__body"><h2 class="clearfix"><a class="fleft" href="https://book.douban.com/subject/1/">落在我身上的雨</a></h2>
  <div class="subject-tags"><span class="tag">文学</span><span class="tag">连续上榜3个月</span></div></div>
</li>
<li class="media clearfix">
  <div class="media__body"><h2 class="clearfix"><a class="fleft" href="https://book.douban.com/subject/2/">长夜难明</a></h2>
  <div class="subject-tags"><span class="tag">小说</span><span class="tag">连续上榜2个月</span></div></div>
</li>
</ul>
"""


def make_fetcher(fail_keys=()):
    pages = {
        'jjwxc': JJWXC_HTML,
        'fanqie': FANQIE_HTML,
        'douban': DOUBAN_HTML,
    }

    def fetcher(url, encoding=None):
        for key, html in pages.items():
            if key in url:
                if key in fail_keys:
                    raise RuntimeError('network down')
                return html
        raise AssertionError(f'未知地址：{url}')

    return fetcher


def test_parse_jjwxc_skips_rows_without_type():
    entries = parse_jjwxc(JJWXC_HTML)
    assert [e['title'] for e in entries] == ['[SD同人]南海真夏', '歧路']
    assert entries[0]['tag'] == '言情-近代现代'


def test_parse_fanqie_reads_categories_and_books():
    entries = parse_fanqie(FANQIE_HTML)
    tags = [e['tag'] for e in entries]
    assert tags == ['西方奇幻', '东方仙侠', '科幻末世', '古风世情', '']
    assert entries[-1]['title'] == '伪穿古，朝武皆素材'
    assert parse_fanqie('<html></html>') == []


def test_trends_aggregate_and_normalize(tmp_path):
    payload = get_genre_trends(cache_path=str(tmp_path / 'trend.json'), fetcher=make_fetcher())

    assert payload['stale'] is False
    assert payload['total_books'] == 5  # 同书跨榜去重：晋江 2 + 番茄 1 + 豆瓣 2
    assert [s['ok'] for s in payload['sources']] == [True, True, True]
    assert [s['count'] for s in payload['sources']] == [10, 5, 2]
    assert [s['unit'] for s in payload['sources']] == ['榜', '分类', '榜']
    assert [r['name'] for r in payload['sources'][0]['ranks']] == ['月度榜', '季度榜', '半年榜', '总分榜', '字数榜']

    genres = {g['key']: g for g in payload['hot_genres']}
    assert set(genres) == {'tongren', 'yanqing', 'qihuan', 'xianxia', 'kehuan', 'lishi'}
    assert genres['tongren']['name'] == '同人'
    assert genres['tongren']['count'] == 1
    assert genres['tongren']['samples'] == ['[SD同人]南海真夏']
    assert genres['tongren']['sample_kind'] == 'book'
    assert genres['tongren']['book_count'] == 1
    assert genres['tongren']['platforms'] == ['晋江文学城']
    assert genres['xianxia']['count'] == 1
    assert genres['xianxia']['samples'] == ['东方仙侠（男频分类）']
    assert genres['xianxia']['sample_kind'] == 'category'
    assert genres['xianxia']['book_count'] == 0
    assert genres['xianxia']['platforms'] == ['番茄小说']
    assert sum(g['count'] for g in payload['hot_genres']) == 6
    assert len(payload['books']) == 5  # 5 本，同书跨榜去重
    assert {b['title'] for b in payload['books']} == {
        '[SD同人]南海真夏', '歧路', '伪穿古，朝武皆素材', '落在我身上的雨', '长夜难明',
    }
    assert payload['books'][0].keys() == {'title', 'source', 'rank', 'genre', 'genre_name'}

    assert sorted(t['name'] for t in payload['hot_tags']) == ['小说', '文学']
    assert payload['hot_tags'][0]['platforms'] == ['豆瓣读书']
    assert payload['updated_at']
    assert payload['next_update_at']


def test_trends_uses_cache_within_ttl(tmp_path):
    cache = str(tmp_path / 'trend.json')
    first = get_genre_trends(cache_path=cache, fetcher=make_fetcher())

    def broken(url, encoding=None):
        raise RuntimeError('should not be called')

    second = get_genre_trends(cache_path=cache, fetcher=broken)
    assert second['cached'] is True
    assert second['hot_genres'] == first['hot_genres']


def test_trends_single_source_failure_degrades(tmp_path):
    payload = get_genre_trends(cache_path=str(tmp_path / 'trend.json'), fetcher=make_fetcher({'fanqie'}))
    by_key = {s['key']: s for s in payload['sources']}
    assert by_key['jjwxc']['ok'] is True
    assert by_key['fanqie']['ok'] is False
    assert 'network down' in by_key['fanqie']['error']
    assert {g['key'] for g in payload['hot_genres']} == {'tongren', 'yanqing'}


def test_trends_all_failed_without_cache_returns_empty(tmp_path):
    def broken(url, encoding=None):
        raise RuntimeError('network down')

    payload = get_genre_trends(cache_path=str(tmp_path / 'trend.json'), fetcher=broken)
    assert payload['hot_genres'] == [] and payload['hot_tags'] == []
    assert all(s['ok'] is False for s in payload['sources'])


def test_trends_all_failed_returns_stale_cache(tmp_path):
    cache = str(tmp_path / 'trend.json')
    get_genre_trends(cache_path=cache, fetcher=make_fetcher())

    def broken(url, encoding=None):
        raise RuntimeError('network down')

    payload = get_genre_trends(cache_path=cache, fetcher=broken, ttl=0)
    assert payload['stale'] is True
    assert payload['cached'] is True


def test_trends_route(client, monkeypatch, tmp_path):
    from services import trend_service

    monkeypatch.setattr(trend_service, '_fetch', make_fetcher())
    monkeypatch.setattr(trend_service, '_cache_path', lambda cache_path=None: str(tmp_path / 'trend.json'))
    response = client.get('/api/novels/meta/genres/trends')
    body = json.loads(response.data.decode('utf-8'))
    assert body['code'] == 200
    assert body['data']['hot_genres']
    assert body['data']['sources']


def test_match_genre_priority_table():
    """先命中更具体的题材，避免「都和言情」这类组合被宽泛词抢走"""
    cases = {
        '同人': 'tongren', '[SD同人]南海真夏 言情-近代现代': 'tongren', '女频衍生': 'tongren',
        '快穿': 'wuxian', '规则怪谈': 'wuxian', '无限流': 'wuxian',
        '恐怖': 'kongbu', '惊悚': 'kongbu',
        '悬疑灵异': 'xuanyi', '悬疑脑洞': 'xuanyi', '侦探': 'xuanyi',
        '古代言情': 'yanqing', '纯爱-架空历史': 'yanqing', '青春甜宠': 'yanqing',
        '都市修真': 'xianxia', '东方仙侠': 'xianxia',
        '传统玄幻': 'xuanhuan', '都市高武': 'xuanhuan',
        '西方奇幻': 'qihuan', '武侠': 'wuxia',
        '科幻末世': 'kehuan', '星际': 'kehuan',
        '古风世情': 'lishi', '抗战谍战': 'lishi', '年代': 'lishi',
        '游戏体育': 'youxi', '电竞': 'youxi',
        '都市日常': 'dushi', '豪门总裁': 'dushi', '种田': 'dushi',
    }
    for text, expected in cases.items():
        assert _match_genre(text) == expected, text
    assert _match_genre('文学') == ''
    assert _match_genre('') == ''


def test_clean_strips_tags_entities_and_whitespace():
    assert _clean('<a href="#"> &nbsp;剑  <b>来</b>&amp; </a>') == '剑 来&'
    assert _clean(None) == ''


def test_parse_fanqie_invalid_or_missing_state():
    assert parse_fanqie('') == []
    assert parse_fanqie('window.__INITIAL_STATE__={bad json') == []
    assert parse_fanqie('window.__INITIAL_STATE__={"rank":{}}') == []


def test_parse_douban_filters_recurring_tags():
    entries = parse_douban(DOUBAN_HTML)
    assert entries == [
        {'title': '落在我身上的雨', 'tag': '文学'},
        {'title': '长夜难明', 'tag': '小说'},
    ]
    assert parse_douban('') == []


def _result(entries, key='test', name='测试源'):
    return {
        'key': key, 'name': name, 'ok': True, 'count': len(entries), 'error': '',
        'ranks': [{'name': '测试榜', 'ok': True, 'count': len(entries), 'error': '', 'entries': entries}],
    }


def test_aggregate_limits_samples_and_hot_tags():
    entries = [{'title': f'玄幻作品{i}', 'tag': '玄幻'} for i in range(15)]
    for index in range(15):
        for _ in range(15 - index):
            entries.append({'title': '', 'tag': f'标签{index:02d}'})

    payload = _aggregate([_result(entries)])
    genre = payload['hot_genres'][0]
    assert genre['key'] == 'xuanhuan' and genre['count'] == 15 and genre['book_count'] == 15
    assert genre['sample_kind'] == 'book'
    assert len(genre['samples']) == 10  # 样本最多 10 条
    assert genre['samples'][0] == '玄幻作品0'
    assert payload['total_books'] == 15  # 只有带书名的条目计入书籍数
    assert len(payload['books']) == 15
    assert payload['books'][0] == {
        'title': '玄幻作品0', 'source': '测试源', 'rank': '测试榜',
        'genre': 'xuanhuan', 'genre_name': '玄幻',
    }

    assert len(payload['hot_tags']) == 15  # 上限内全部保留，不再截断热门标签
    assert [tag['count'] for tag in payload['hot_tags']] == [1] * 15  # 同一标签跨榜去重
    assert [tag['name'] for tag in payload['hot_tags']] == [f'标签{i:02d}' for i in range(15)]


def test_aggregate_equal_count_sorted_by_name_and_ratio():
    entries = [
        {'title': '甲', 'tag': '仙侠'},
        {'title': '乙', 'tag': '历史'},
        {'title': '丙', 'tag': '同人'},
    ]
    payload = _aggregate([_result(entries)])
    assert [g['name'] for g in payload['hot_genres']] == ['仙侠', '历史', '同人']
    assert all(g['count'] == 1 and g['ratio'] == 0.333 for g in payload['hot_genres'])
    assert payload['total_books'] == 3
    assert payload['hot_tags'] == []


def test_aggregate_ignores_empty_entries():
    payload = _aggregate([_result([{'title': '', 'tag': ''}, {'title': '无名', 'tag': ''}])])
    assert payload == {
        'total_books': 1,
        'hot_genres': [],
        'hot_tags': [],
        'books': [{'title': '无名', 'source': '测试源', 'rank': '测试榜', 'genre': '', 'genre_name': ''}],
    }


def test_trends_corrupted_cache_refetches(tmp_path):
    cache = tmp_path / 'trend.json'
    cache.write_text('{broken', encoding='utf-8')
    calls = []

    def fetcher(url, encoding=None):
        calls.append(url)
        return make_fetcher()(url, encoding)

    payload = get_genre_trends(cache_path=str(cache), fetcher=fetcher)
    assert len(calls) == RANK_CALLS
    assert payload['cached'] is False and payload['hot_genres']


def test_trends_force_refresh_skips_cache(tmp_path):
    cache = str(tmp_path / 'trend.json')
    calls = []

    def fetcher(url, encoding=None):
        calls.append(url)
        return make_fetcher()(url, encoding)

    get_genre_trends(cache_path=cache, fetcher=fetcher)
    assert len(calls) == RANK_CALLS

    payload = get_genre_trends(cache_path=cache, fetcher=fetcher, force_refresh=True)
    assert len(calls) == RANK_CALLS * 2
    assert payload['cached'] is False


def test_trends_cache_write_failure_still_returns_data(tmp_path):
    # 传入目录路径，写入必然失败，但接口仍应返回本次抓取结果
    payload = get_genre_trends(cache_path=str(tmp_path), fetcher=make_fetcher())
    assert payload['hot_genres']
    assert payload['total_books'] == 5


def test_trends_route_forwards_refresh(client, monkeypatch):
    from routes import novel_routes

    captured = []

    def fake(force_refresh=False):
        captured.append(force_refresh)
        return {'hot_genres': [], 'hot_tags': [], 'sources': [], 'updated_at': '', 'stale': False}

    monkeypatch.setattr(novel_routes, 'get_genre_trends', fake)
    client.get('/api/novels/meta/genres/trends')
    client.get('/api/novels/meta/genres/trends?refresh=true')
    client.get('/api/novels/meta/genres/trends?refresh=0')
    assert captured == [False, True, False]


def test_refresh_boundary_uses_latest_four_am():
    assert _refresh_boundary(datetime(2026, 12, 1, 3, 59)) == datetime(2026, 11, 30, 4, 0)
    assert _refresh_boundary(datetime(2026, 12, 1, 4, 0)) == datetime(2026, 12, 1, 4, 0)
    assert _refresh_boundary(datetime(2026, 12, 1, 10, 0)) == datetime(2026, 12, 1, 4, 0)


def _write_cache(path, saved_at):
    path.write_text(
        json.dumps({'version': CACHE_VERSION, 'saved_at': saved_at.timestamp(),
                    'payload': {'hot_genres': []}}, ensure_ascii=False),
        encoding='utf-8',
    )


def test_refresh_if_due_skips_cache_updated_after_four(tmp_path):
    cache = tmp_path / 'trend.json'
    _write_cache(cache, datetime(2026, 12, 1, 5, 0))
    calls = []

    def fetcher(url, encoding=None):
        calls.append(url)
        return make_fetcher()(url, encoding)

    result = refresh_if_due(cache_path=str(cache), fetcher=fetcher, now=datetime(2026, 12, 1, 10, 0))
    assert result is None
    assert calls == []


def test_refresh_if_due_refreshes_when_started_after_four(tmp_path):
    # 启动时已过 04:00，而缓存停留在 03:00，属于「启动错过 04:00」必须补更新
    cache = tmp_path / 'trend.json'
    _write_cache(cache, datetime(2026, 12, 1, 3, 0))
    payload = refresh_if_due(cache_path=str(cache), fetcher=make_fetcher(),
                             now=datetime(2026, 12, 1, 10, 0))
    assert payload and payload['hot_genres']
    assert payload['cached'] is False


def test_refresh_if_due_refreshes_without_cache(tmp_path):
    cache = tmp_path / 'trend.json'
    payload = refresh_if_due(cache_path=str(cache), fetcher=make_fetcher(),
                             now=datetime(2026, 12, 1, 2, 0))
    assert payload and payload['hot_genres']
    assert cache.exists()
