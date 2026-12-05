"""临时质量分析脚本（用完即删）：量化当前《鬼鬼鬼》正文的模板化/重复/钩子/长度问题。"""
import pymysql
import re
from collections import Counter

conn = pymysql.connect(host='127.0.0.1', port=3306, user='root', password='root',
                       database='novel_writer', charset='utf8mb4')
cur = conn.cursor(pymysql.cursors.DictCursor)

# 激活的 skill 版本
cur.execute("SELECT id, name, status, is_default FROM skill_versions ORDER BY id")
print("=== Skill 版本 ===")
for r in cur.fetchall():
    print(r)

# 小说 36 的卷
cur.execute("SELECT id, volume_number, title, planned_chapters FROM volumes WHERE novel_id=36 ORDER BY volume_number")
vols = cur.fetchall()
print("\n=== 卷 ===")
for v in vols:
    print(v)

vid = 91
cur.execute("""SELECT chapter_number, title, CHAR_LENGTH(content) AS clen, content,
                      outline, cliffhanger, status
               FROM chapters WHERE volume_id=%s ORDER BY chapter_number""", (vid,))
chs = cur.fetchall()

print(f"\n=== 卷 {vid} 章节概览（共 {len(chs)} 章）===")
print(f"{'#':>3} {'字数':>5}  {'开头前18字':<20} {'章末钩子前30字'}")
openings = []
cliffhangers = []
lengths = []
for c in chs:
    content = c['content'] or ''
    clen = c['clen'] or 0
    lengths.append(clen)
    # 开头第一段前若干字
    first_para = re.split(r'\n+', content.strip())[0] if content.strip() else ''
    opening = first_para[:18].replace('\n', ' ')
    openings.append(first_para[:20])
    ch_text = (c['cliffhanger'] or '')[:30].replace('\n', ' ')
    cliffhangers.append(c['cliffhanger'] or '')
    print(f"{c['chapter_number']:>3} {clen:>5}  {opening:<20} {ch_text}")

print(f"\n字数：min={min(lengths)} max={max(lengths)} avg={sum(lengths)//len(lengths)}  >3400的章数={sum(1 for l in lengths if l>3400)}  <2500的章数={sum(1 for l in lengths if l<2500)}")

# 开头句式模板化：统计前 6 字的高频前缀
print("\n=== 开头前 6 字高频（模板化检测）===")
prefixes = [re.sub(r'[^\u4e00-\u9fff]', '', o)[:6] for o in openings]
for p, cnt in Counter(prefixes).most_common(10):
    print(f"  {cnt}x  {p}")

# 开头前 10 字与相邻章近似度
print("\n=== 相邻章开头前 10 字重合 ===")
def norm(s):
    return re.sub(r'[^\w\u4e00-\u9fff]', '', s)
for i in range(1, len(openings)):
    a, b = norm(openings[i-1])[:10], norm(openings[i])[:10]
    if a and b and (a == b or a[:6] == b[:6]):
        print(f"  第{i}章 vs 第{i+1}章 开头近似: {a} / {b}")

# 章末钩子：倒计时/数字型检测
print("\n=== 章末钩子多样性 ===")
countdown_pat = re.compile(r'(分钟|秒|小时|点前|点钟|第[一二三四五六七八九十\d]+声|倒计时|指针|\d+|\b一二三四五六七八九十\b)')
cd_count = sum(1 for c in cliffhangers if c and countdown_pat.search(c))
print(f"含数字/倒计时型钩子的章节: {cd_count}/{len(cliffhangers)}")
for i, c in enumerate(cliffhangers, 1):
    tag = '[倒计时/数字]' if (c and countdown_pat.search(c)) else ''
    print(f"  第{i}章 {tag} {c[:50]}")

# 章纲核心事件重复检测（12字切片重合率）
print("\n=== 章纲核心事件相似度矩阵（仅显示 >30% 的对）===")
def shingles(text, size=12):
    t = re.sub(r'[^\w\u4e00-\u9fff]', '', text or '')
    if len(t) < size:
        return set()
    return {t[i:i+size] for i in range(len(t)-size+1)}

outlines = []
for c in chs:
    o = c['outline'] or ''
    # 取"本章核心事件："那一行
    m = re.search(r'本章核心事件[：:]\s*(.+)', o)
    outlines.append((c['chapter_number'], m.group(1) if m else o[:60]))

for i in range(len(outlines)):
    for j in range(i+1, len(outlines)):
        sa, sb = shingles(outlines[i][1]), shingles(outlines[j][1])
        if not sa or not sb:
            continue
        ratio = len(sa & sb) / len(sa | sb)
        if ratio > 0.3:
            print(f"  第{outlines[i][0]}章 vs 第{outlines[j][0]}章  12字重合 {ratio:.0%}")

conn.close()
