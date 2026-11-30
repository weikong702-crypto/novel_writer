"""榜单题材趋势：抓取公开小说榜单，聚合出热门题材，供灵感页与新建小说使用。

- 多平台、多榜单：晋江 5 个榜单、番茄男/女频分类榜、豆瓣图书榜
- 每条热度都带来源平台，前端可展示「哪些平台在推这个题材」
- 结果做 6 小时本地缓存；单榜失败自动降级，全部失败时回退旧缓存
- 每天 04:00 定时刷新，进程启动时若错过 04:00 会立即补更新
"""
import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import requests
from loguru import logger

from services.genre_service import GENRE_MAP

CACHE_TTL = 6 * 3600
CACHE_VERSION = 5
REFRESH_HOUR = 4
REQUEST_TIMEOUT = 12
MAX_SAMPLES = 10
MAX_HOT_TAGS = 30

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(BASE_DIR, 'data')
CACHE_FILE = 'trend_cache.json'

HEADERS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/120.0 Safari/537.36'),
    'Accept-Language': 'zh-CN,zh;q=0.9',
}

# 关键词按优先级排列：先具体、后宽泛，同一标签只归入第一个命中的题材
GENRE_KEYWORDS = [
    ('tongren', ('同人', '衍生', '二创')),
    ('wuxian', ('无限流', '快穿', '规则怪谈')),
    ('kongbu', ('恐怖', '惊悚')),
    ('xuanyi', ('悬疑', '推理', '灵异', '探案', '侦探')),
    ('yanqing', ('言情', '纯爱', '耽美', '百合', '甜宠', '婚恋', '恋爱', '古言', '现言')),
    ('xianxia', ('仙侠', '修真', '修仙')),
    ('xuanhuan', ('玄幻', '高武')),
    ('qihuan', ('奇幻', '魔法')),
    ('wuxia', ('武侠', '江湖')),
    ('kehuan', ('科幻', '末世', '星际')),
    ('lishi', ('历史', '古代', '古风', '年代', '宫斗', '宅斗', '抗战', '谍战')),
    ('youxi', ('游戏', '体育', '电竞')),
    ('dushi', ('都市', '现代', '职场', '豪门', '总裁', '战神', '赘婿', '种田')),
]

JJWXC_RANKS = [
    ('月度榜', 'https://www.jjwxc.net/topten.php?t=1&p=1'),
    ('季度榜', 'https://www.jjwxc.net/topten.php?t=2&p=1'),
    ('半年榜', 'https://www.jjwxc.net/topten.php?t=3&p=1'),
    ('总分榜', 'https://www.jjwxc.net/topten.php?t=4&p=1'),
    ('字数榜', 'https://www.jjwxc.net/topten.php?t=5&p=1'),
]

SOURCES = [
    {
        'key': 'jjwxc', 'name': '晋江文学城', 'kind': 'jjwxc', 'encoding': 'gbk',
        'ranks': [{'name': name, 'url': url} for name, url in JJWXC_RANKS],
    },
    {
        'key': 'fanqie', 'name': '番茄小说', 'kind': 'fanqie', 'encoding': '', 'unit': '分类',
        'ranks': [{'name': '男/女频分类榜', 'url': 'https://fanqienovel.com/rank'}],
    },
    {
        'key': 'douban', 'name': '豆瓣读书', 'kind': 'douban', 'encoding': '',
        'ranks': [{'name': '虚构类图书榜', 'url': 'https://book.douban.com/chart'}],
    },
]


def _clean(text):
    """去掉 HTML 标签与实体，压缩空白"""
    text = re.sub(r'<[^>]+>', '', text or '')
    text = text.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&#39;', "'")
    return re.sub(r'\s+', ' ', text).strip()


def parse_jjwxc(html, rank=None):
    """晋江榜单：每行含 onebook 链接与「类型-年代」列"""
    entries = []
    for row in re.split(r'<tr', html or '')[1:]:
        title_match = re.search(r'<a[^>]+onebook[^>]*>(.*?)</a>', row, re.S)
        if not title_match:
            continue
        title = _clean(title_match.group(1)).strip('《》')
        tag = ''
        for cell in re.findall(r'<td[^>]*align="center"[^>]*>(.*?)</td>', row, re.S):
            cell_text = _clean(cell)
            if re.search(r'[\u4e00-\u9fa5]+-[\u4e00-\u9fa5]+', cell_text):
                tag = cell_text
                break
        if title and tag:
            entries.append({'title': title, 'tag': tag})
    return entries


def parse_fanqie(html, rank=None):
    """番茄榜单：从 __INITIAL_STATE__ 中取男/女频分类与上榜书名"""
    marker = '__INITIAL_STATE__='
    index = (html or '').find(marker)
    if index < 0:
        return []
    try:
        data, _ = json.JSONDecoder().raw_decode(html[index + len(marker):])
    except ValueError:
        return []
    rank_data = data.get('rank') or {}
    entries = []
    category_types = rank_data.get('rankCategoryTypeList') or {}
    for gender, label in (('male', '男频分类'), ('female', '女频分类')):
        for item in category_types.get(gender) or []:
            name = (item.get('name') or '').strip()
            if name:
                entries.append({'title': '', 'tag': name, 'label': label})
    for book in rank_data.get('book_list') or []:
        title = (book.get('bookName') or '').strip()
        # 页面书名为字体混淆字符，含私用区字符时不入库展示
        if title and not any('\ue000' <= ch <= '\uf8ff' for ch in title):
            entries.append({'title': title, 'tag': (book.get('category') or '').strip()})
    return entries


def parse_douban(html, rank=None):
    """豆瓣读书榜单：每个条目取第一个非「连续上榜」标签"""
    entries = []
    for block in re.findall(r'<li class="media clearfix">(.*?)</li>', html or '', re.S):
        title_match = re.search(r'<a class="fleft"[^>]*>(.*?)</a>', block, re.S)
        title = _clean(title_match.group(1)) if title_match else ''
        tags = [_clean(t) for t in re.findall(r'<span class="tag">(.*?)</span>', block, re.S)]
        tags = [t for t in tags if t and '连续上榜' not in t]
        if tags:
            entries.append({'title': title, 'tag': tags[0]})
    return entries


PARSERS = {'jjwxc': parse_jjwxc, 'fanqie': parse_fanqie, 'douban': parse_douban}


def _fetch(url, encoding=None):
    response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
    if response.status_code != 200:
        raise RuntimeError(f'HTTP {response.status_code}')
    if encoding:
        response.encoding = encoding
    return response.text


def _match_genre(text):
    for key, keywords in GENRE_KEYWORDS:
        if any(word in text for word in keywords):
            return key
    return ''


def _run_rank(fetcher, source, rank):
    result = {'name': rank['name'], 'ok': False, 'count': 0, 'error': '', 'entries': []}
    try:
        text = fetcher(rank['url'], source.get('encoding') or None)
        entries = PARSERS[source['kind']](text, rank)
        if not entries:
            raise ValueError('榜单解析为空')
        for entry in entries:
            entry['rank'] = rank['name']
        result.update(ok=True, count=len(entries), entries=entries)
    except Exception as exc:  # 单榜失败只降级，不影响其他榜单
        logger.warning(f'榜单抓取失败 {source["name"]}-{rank["name"]}: {exc}')
        result['error'] = str(exc)[:80]
    return result


def _fetch_source(fetcher, source):
    ranks = source['ranks']
    with ThreadPoolExecutor(max_workers=min(5, len(ranks))) as pool:
        rank_results = list(pool.map(lambda rank: _run_rank(fetcher, source, rank), ranks))
    ok_ranks = [rank for rank in rank_results if rank['ok']]
    errors = [f'{rank["name"]}: {rank["error"]}' for rank in rank_results if not rank['ok']]
    return {
        'key': source['key'],
        'name': source['name'],
        'unit': source.get('unit', '榜'),
        'ok': bool(ok_ranks),
        'count': sum(rank['count'] for rank in rank_results),
        'error': '；'.join(errors)[:120],
        'ranks': rank_results,
    }


def _aggregate(results):
    """把各榜单条目聚合成题材热度、平台归属、全部上榜书与未归类的热门标签"""
    genre_counts = {}
    book_counts = {}
    book_samples = {}
    category_samples = {}
    platforms = {}
    tag_counts = {}
    tag_platforms = {}
    books = []
    total_books = 0
    # 同一本书可能同时出现在晋江多个榜单，按来源+书名+分类去重，避免热度虚高
    entries = []
    seen_entries = set()
    for result in results:
        source_name = result['name']
        for rank in result['ranks']:
            for entry in rank['entries']:
                title = (entry.get('title') or '').strip()
                tag = (entry.get('tag') or '').strip()
                key = (source_name, title, tag)
                if key in seen_entries:
                    continue
                seen_entries.add(key)
                entries.append((source_name, rank['name'], title, tag, entry))
    for source_name, rank_name, title, tag, entry in entries:
        genre = _match_genre(f'{tag} {title}')
        if title:
            total_books += 1
            books.append({
                'title': title,
                'source': source_name,
                'rank': rank_name,
                'genre': genre,
                'genre_name': GENRE_MAP[genre]['name'] if genre else '',
            })
        if genre:
            genre_counts[genre] = genre_counts.get(genre, 0) + 1
            if title:
                book_counts[genre] = book_counts.get(genre, 0) + 1
                bucket = book_samples.setdefault(genre, [])
                if title not in bucket and len(bucket) < MAX_SAMPLES:
                    bucket.append(title)
            else:
                bucket = category_samples.setdefault(genre, [])
                label = f'{tag}（{entry.get("label") or rank_name}）'
                if label not in bucket and len(bucket) < MAX_SAMPLES:
                    bucket.append(label)
            platform_list = platforms.setdefault(genre, [])
            if source_name not in platform_list:
                platform_list.append(source_name)
        elif tag:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
            tag_platform_list = tag_platforms.setdefault(tag, [])
            if source_name not in tag_platform_list:
                tag_platform_list.append(source_name)

    total = sum(genre_counts.values())
    hot_genres = [{
        'key': key,
        'name': GENRE_MAP[key]['name'],
        'count': count,
        'book_count': book_counts.get(key, 0),
        'ratio': round(count / total, 3) if total else 0,
        'samples': book_samples.get(key) or category_samples.get(key, []),
        'sample_kind': 'book' if book_samples.get(key) else 'category',
        'platforms': platforms.get(key, []),
    } for key, count in sorted(genre_counts.items(), key=lambda item: (-item[1], GENRE_MAP[item[0]]['name']))]
    hot_tags = [{
        'name': name,
        'count': count,
        'platforms': tag_platforms.get(name, []),
    } for name, count in sorted(tag_counts.items(), key=lambda item: (-item[1], item[0]))[:MAX_HOT_TAGS]]
    return {'total_books': total_books, 'hot_genres': hot_genres, 'hot_tags': hot_tags, 'books': books}


def _cache_path(cache_path=None):
    return cache_path or os.path.join(CACHE_DIR, CACHE_FILE)


def _read_cache(path):
    try:
        with open(path, 'r', encoding='utf-8') as handler:
            data = json.load(handler)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get('version') != CACHE_VERSION:
        return {}
    return data if isinstance(data.get('payload'), dict) else {}


def _write_cache(path, payload):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as handler:
            json.dump({'version': CACHE_VERSION, 'saved_at': time.time(), 'payload': payload},
                      handler, ensure_ascii=False)
    except OSError:
        logger.warning('榜单缓存写入失败', exc_info=True)


def _refresh_boundary(now=None):
    """最近一次 04:00 的时间点；04:00 前算前一天"""
    now = now or datetime.now()
    boundary = now.replace(hour=REFRESH_HOUR, minute=0, second=0, microsecond=0)
    return boundary if boundary <= now else boundary - timedelta(days=1)


def refresh_if_due(cache_path=None, fetcher=None, now=None):
    """启动补更新：缓存早于最近一次 04:00 才刷新，未到期返回 None"""
    cached = _read_cache(_cache_path(cache_path))
    saved_at = cached.get('saved_at')
    if saved_at and datetime.fromtimestamp(saved_at) >= _refresh_boundary(now):
        return None
    logger.info('榜单缓存早于最近一次 04:00，开始补更新')
    return get_genre_trends(force_refresh=True, cache_path=cache_path, fetcher=fetcher)


def get_genre_trends(force_refresh=False, cache_path=None, fetcher=None, ttl=None):
    """返回榜单题材聚合结果；ttl 内直接读缓存，抓取全部失败时回退旧缓存"""
    path = _cache_path(cache_path)
    ttl = CACHE_TTL if ttl is None else ttl
    cached = _read_cache(path)
    if not force_refresh and cached and time.time() - cached.get('saved_at', 0) < ttl:
        payload = dict(cached['payload'])
        payload.update(stale=False, cached=True)
        return payload

    fetcher = fetcher or _fetch
    results = [_fetch_source(fetcher, source) for source in SOURCES]

    if not any(result['ok'] for result in results) and cached:
        payload = dict(cached['payload'])
        payload.update(stale=True, cached=True)
        return payload

    payload = _aggregate(results)
    now = datetime.now()
    payload.update(
        sources=[{
            'key': result['key'],
            'name': result['name'],
            'unit': result['unit'],
            'ok': result['ok'],
            'count': result['count'],
            'error': result['error'],
            'ranks': [{'name': rank['name'], 'ok': rank['ok'],
                       'count': rank['count'], 'error': rank['error']}
                      for rank in result['ranks']],
        } for result in results],
        updated_at=now.strftime('%Y-%m-%d %H:%M:%S'),
        next_update_at=(_refresh_boundary(now) + timedelta(days=1)).strftime('%Y-%m-%d %H:%M'),
        stale=False,
        cached=False,
    )
    if any(result['ok'] for result in results):
        _write_cache(path, payload)
    return payload


def start_daily_scheduler(app=None):
    """每分钟检查一次是否已过 04:00 且当天未更新；不依赖进程在 04:00 保持运行"""
    def loop():
        while True:
            try:
                refresh_if_due()
            except Exception:
                logger.warning('榜单定时更新失败，稍后重试', exc_info=True)
            time.sleep(60)

    threading.Thread(target=loop, name='trend-daily-refresh', daemon=True).start()
