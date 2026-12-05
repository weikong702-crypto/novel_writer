"""端到端冒烟：预置 2 章模板化开头+倒计时钩子，真实生成第 3 章，验证新防线不报错且生效。"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from run import app
from config import db
from models import Novel, Volume, Chapter, Foreshadowing
from agents.content_agent import (TARGET_MIN, TARGET_MAX, _opening_head,
                                  _is_countdown_hook, _opening_too_similar)

MODEL = 'qwen2.5:7b'
FILLER = ("他屏住呼吸，指尖贴着冰冷的墙面，一点一点往前挪。"
          "走廊尽头的灯忽明忽暗，像有人在远处一下一下拨着开关。"
          "风声从裂缝里钻进来，带着一股陈年的霉味。") * 40  # ~1200字一段

def make_content(opening, cliffhanger):
    body = opening + FILLER
    while len(body) < 2700:
        body += FILLER
    return body + "\n" + cliffhanger

def run():
    with app.app_context():
        # 清理上次残留（先删伏笔避免级联 NOT NULL 报错）
        for old in Novel.query.filter_by(title='【冒烟】质量防线验证').all():
            Foreshadowing.query.filter_by(novel_id=old.id).delete()
            db.session.delete(old)
        db.session.commit()

        novel = Novel(title='【冒烟】质量防线验证', genre='xuanhuan',
                      setting='一个关于守夜人的悬疑故事。', writing_mode='long')
        db.session.add(novel); db.session.commit()
        vol = Volume(novel_id=novel.id, volume_number=1, title='第一卷',
                     planned_chapters=3, summary='守夜人林默遭遇怪事。')
        db.session.add(vol); db.session.commit()

        seed = [
            (1, '第一章', '林默发现巡夜记录被人篡改。',
             '林默没有停下脚步。', '三分钟后，钟楼就要敲响第十二声。'),
            (2, '第二章', '林默追踪篡改记录的黑影。',
             '林默没回头，巷子里的脚步声越来越近。', '还剩两分钟，铁门就要彻底锁死。'),
        ]
        for num, title, outline, opening, cliff in seed:
            ch = Chapter(volume_id=vol.id, chapter_number=num, title=title,
                         outline=f'本章核心事件：{outline}\n出场角色：林默',
                         content=make_content(opening, cliff),
                         cliffhanger=cliff, status='completed')
            db.session.add(ch)
        db.session.commit()

        ch3 = Chapter(volume_id=vol.id, chapter_number=3, title='第三章',
                      outline='本章核心事件：林默在钟楼顶层发现守夜人日志的最后一页，'
                              '上面写着自己的名字。\n出场角色：林默',
                      status='draft')
        db.session.add(ch3); db.session.commit()
        cid = ch3.id

        client = app.test_client()
        print(f"=== 开始真实生成第 3 章（模型 {MODEL}）===", flush=True)
        resp = client.post(f'/api/chapters/{cid}/generate-content',
                           json={'model': MODEL, 'style_rewrite': True})
        print(f"HTTP {resp.status_code}", flush=True)
        data = resp.get_json()
        if resp.status_code != 200:
            print("FAIL:", data); return
        print("生成完成，开始校验...", flush=True)

        ch3 = db.session.get(Chapter, cid)
        content = ch3.content or ''
        opening = _opening_head(content, 12)
        prev_texts = [c.content for c in Chapter.query.filter_by(volume_id=vol.id)
                      .filter(Chapter.chapter_number < 3).order_by(Chapter.chapter_number)]
        checks = {
            '正文非空': bool(content.strip()),
            f'长度达标({TARGET_MIN}-{TARGET_MAX})': TARGET_MIN <= len(content) <= int(TARGET_MAX * 1.08),
            '开头不雷同前两章': not _opening_too_similar(content, prev_texts),
            f'开头不是"林默没…"({opening})': not opening.startswith('林默没'),
            '钩子非倒计时(因前两章是)': not _is_countdown_hook(ch3.cliffhanger or ''),
            '无异常报错': resp.status_code == 200,
        }
        print(f"\n第3章 字数={len(content)}  开头={opening!r}")
        print(f"第3章 钩子={ch3.cliffhanger!r}")
        print("\n=== 校验结果 ===")
        all_ok = True
        for k, v in checks.items():
            print(f"  [{'OK' if v else 'FAIL'}] {k}")
            all_ok = all_ok and v
        print("\n结果:", "全部通过 ✅" if all_ok else "存在失败 ❌")
        # 清理（先删伏笔，避免级联把 novel_id 置空触发 NOT NULL 报错）
        try:
            Foreshadowing.query.filter_by(novel_id=novel.id).delete()
            db.session.delete(novel)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            print(f"  (清理失败，不影响校验结果: {e})")
        return all_ok

if __name__ == '__main__':
    ok = run()
    sys.exit(0 if ok else 1)
