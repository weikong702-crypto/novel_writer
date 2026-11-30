"""前端联调 Mock 数据脚本

用法（在 backend 目录下执行）：
    .\\venv\\Scripts\\python.exe scripts\\seed_demo_data.py

行为：
1. 删除所有标题以「【演示】」开头的小说及其全部子数据（可重复执行，结果稳定）
2. 写入两本演示小说，覆盖已完成 / 仅有章纲 / 空章等不同前端状态
3. 打印所有关键 ID，前端可直接拿去联调

不调用 AI、不依赖 Ollama，纯静态数据。
"""
import json
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import create_app, db  # noqa: E402
from models.novel import (  # noqa: E402
    Novel, Volume, Chapter, Character, CharacterRelationship,
    CharacterStateSnapshot, Item, MemoryItem, ChapterMemoryRef,
    GroupSummary, Foreshadowing, ChapterVersion, GenerationTask,
    VolumeSummary, MajorEvent, ReadingProgress,
)

DEMO_PREFIX = '【演示】'


def _para(*paragraphs):
    return '\n\n'.join(paragraphs)


def purge_demo_data():
    """删除所有演示小说，按依赖顺序清理没有 ORM 级联的子表"""
    novels = Novel.query.filter(Novel.title.like(f'{DEMO_PREFIX}%')).all()
    if not novels:
        return 0

    for novel in novels:
        volumes = Volume.query.filter_by(novel_id=novel.id).all()
        volume_ids = [v.id for v in volumes]
        chapter_ids = [
            c.id for c in Chapter.query.filter(Chapter.volume_id.in_(volume_ids)).all()
        ] if volume_ids else []

        if chapter_ids:
            ChapterVersion.query.filter(ChapterVersion.chapter_id.in_(chapter_ids)).delete(
                synchronize_session=False)
            Foreshadowing.query.filter(Foreshadowing.chapter_id.in_(chapter_ids)).delete(
                synchronize_session=False)
            MajorEvent.query.filter(MajorEvent.chapter_id.in_(chapter_ids)).delete(
                synchronize_session=False)
            CharacterStateSnapshot.query.filter(
                CharacterStateSnapshot.chapter_id.in_(chapter_ids)).delete(synchronize_session=False)
            ChapterMemoryRef.query.filter(ChapterMemoryRef.chapter_id.in_(chapter_ids)).delete(
                synchronize_session=False)
        if volume_ids:
            VolumeSummary.query.filter(VolumeSummary.volume_id.in_(volume_ids)).delete(
                synchronize_session=False)

        Foreshadowing.query.filter_by(novel_id=novel.id).delete(synchronize_session=False)
        MajorEvent.query.filter_by(novel_id=novel.id).delete(synchronize_session=False)
        ReadingProgress.query.filter_by(novel_id=novel.id).delete(synchronize_session=False)
        GenerationTask.query.filter_by(novel_id=novel.id).delete(synchronize_session=False)
        MemoryItem.query.filter_by(novel_id=novel.id).delete(synchronize_session=False)
        Item.query.filter_by(novel_id=novel.id).delete(synchronize_session=False)
        CharacterRelationship.query.filter_by(novel_id=novel.id).delete(synchronize_session=False)
        Character.query.filter_by(novel_id=novel.id).delete(synchronize_session=False)

        for volume in volumes:
            db.session.delete(volume)
        db.session.delete(novel)

    db.session.commit()
    return len(novels)


CHAPTER_1_CONTENT = _para(
    '雨下了整整三天。',
    '林渊站在山门外，任雨水顺着眉骨滑进衣领。他今年十六岁，身上那件洗得发白的青布衫是母亲留下的最后一件东西，袖口已经磨出了毛边。',
    '“下一个。”执事的声音从石阶上传来，平板得像一块墓碑。',
    '他抬起脚，一步一步走上去。石阶共有九百九十九级，每一级都刻着前人的名字——那些在测灵大典上被选中的人，那些后来成了传说的人。',
    '林渊没有看那些名字。他只看着自己的鞋尖，看着泥水在青石上留下一串很快就被雨抹掉的印子。',
    '测灵石是一块三人高的黑色玉石，表面流转着淡淡的光。执事把他的手按上去，石头沉默了很久。',
    '久到人群中开始有人发笑。',
    '“废灵根。”执事终于开口，语气里没有惋惜，只有例行公事的疲倦，“下等，无宗门可入。”',
    '哄笑声一下子炸开。有人拍着同伴的肩膀，有人高声喊着什么，雨声都盖不住。',
    '林渊收回手，掌心还留着石头的凉。他没有辩解，也没有哭。他只是转过身，准备走下那九百九十九级石阶。',
    '就在这时，人群的最后面，一个披着灰袍的老人笑了。',
    '那笑容很轻，像是看见了什么有趣的东西。他抬起枯瘦的手指，隔着雨幕，点了点林渊的方向。',
    '“此子，”老人说，声音不大，却让整个山门安静下来，“我要了。”',
)

CHAPTER_2_CONTENT = _para(
    '灰袍老人住在后山最偏的一间竹屋里。',
    '屋里没有灵器，没有丹药，只有堆到房梁的旧书。林渊第一次进去时，被灰尘呛得连打了三个喷嚏。',
    '“从今天起，你替我晒书。”老人说完就躺在竹椅上睡着了，睡得极沉，胸口几乎没有起伏。',
    '林渊花了一整天把书搬到院子里。他一本一本摊开，又一页一页抚平那些卷起的边角。',
    '第三本书的夹层里，掉出一张泛黄的纸。纸上只有半句话：星海将倾，罗盘指北。',
    '他愣了很久，把纸小心地折好，塞回原处。',
    '傍晚收书时，老人不知何时醒了，正坐在门槛上看着他。',
    '“看到了？”',
    '林渊点头也不是，摇头也不是。',
    '老人笑起来，笑声像破风箱：“看到就好。看到，说明你还活着。”',
    '那天夜里，林渊第一次梦见星空。星星在梦里一颗接一颗地熄灭，只剩最北的一颗，始终亮着。',
)

CHAPTER_3_CONTENT = _para(
    '山下的镇子叫落星镇，每逢初一十五都有集市。',
    '林渊跟着苏晚第一次下山。苏晚比他早入门两年，是老人唯一承认过的弟子，也是唯一一个不叫他“废灵根”的人。',
    '“别乱看。”苏晚说，“这里一半的人身上都有东西。”',
    '林渊不明白。直到他在摊位前看见那把断剑。',
    '剑只有半截，锈得几乎看不出原色，却被放在最贵的位置。摊主是个瞎眼的老妇，一直低着头数铜钱。',
    '林渊伸手的瞬间，断剑轻轻震了一下。',
    '很轻，轻到只有他一个人感觉到。',
    '“买不起就别碰。”旁边有人嗤笑。',
    '苏晚拉了他一把，压低声音：“走。”',
    '走出十几步，林渊回头。瞎眼老妇正抬起头，没有眼睛的脸上，朝着他的方向，缓缓地笑了一下。',
)

VOLUME_2_CHAPTER_1_OUTLINE = (
    '林渊带着断剑回到宗门，发现老人失踪，竹屋被翻乱，只留下一枚刻着星纹的铜牌。'
    '他必须在宗门大比前查明真相，同时躲避执事堂的盘问。'
)

CHAPTER_1_OUTLINE = (
    '测灵大典：林渊被测出废灵根遭众人嘲笑，灰袍老人在人群后开口收徒。'
    '埋设伏笔：老人为何看中废灵根。'
)


def seed():
    now = datetime.now()

    # ---------- 小说一：状态完整，适合详情 / 阅读 / 伏笔 / 版本联调 ----------
    novel = Novel(
        title=f'{DEMO_PREFIX}星海归途',
        setting='东方玄幻。灵气复苏三千年后的九州，宗门林立，星象可测命数。',
        global_summary=(
            '主角林渊被测出废灵根，被宗门弃如敝履，却被隐居后山的灰袍老人收为弟子。'
            '他随身携带的半张残纸、一把断剑与一枚青铜罗盘，逐渐指向一场席卷九州的星海之变。'
            '全书共三卷：入山、下山、星海。'
        ),
    )
    db.session.add(novel)
    db.session.flush()

    volume1 = Volume(
        novel_id=novel.id, volume_number=1, title='第一卷 入山',
        summary='林渊入宗门，拜灰袍老人为师，在落星镇初遇断剑与星图。',
        status='completed',
    )
    volume2 = Volume(
        novel_id=novel.id, volume_number=2, title='第二卷 下山',
        summary='老人失踪，林渊携断剑下山，卷入宗门大比与星纹铜牌之谜。',
        status='draft',
    )
    db.session.add_all([volume1, volume2])
    db.session.flush()

    ch1 = Chapter(
        volume_id=volume1.id, chapter_number=1, title='第一章 测灵大典',
        outline=CHAPTER_1_OUTLINE,
        content=CHAPTER_1_CONTENT,
        detailed_summary=(
            '林渊在测灵大典上被测出废灵根，遭同门嘲笑。灰袍老人在人群后开口收他为徒，'
            '众人震惊。林渊随老人走后山。'
        ),
        medium_summary='林渊被测出废灵根，灰袍老人当众收徒。',
        condensed_summary='废灵根少年被神秘老人收为弟子。',
        cliffhanger='老人只说了半句关于林渊身世的话。',
        status='completed', is_important=True,
    )
    ch2 = Chapter(
        volume_id=volume1.id, chapter_number=2, title='第二章 竹屋晒书',
        outline='林渊在竹屋晒书，发现夹层残纸「星海将倾，罗盘指北」，夜里梦见星辰熄灭。',
        content=CHAPTER_2_CONTENT,
        detailed_summary='林渊替老人晒书，从旧书夹层发现半张残纸，纸上写着星海与罗盘。老人对此并不意外。',
        medium_summary='林渊发现星海残纸，老人态度反常。',
        condensed_summary='残纸现世，罗盘指北。',
        cliffhanger='老人说：看到就好，说明你还活着。',
        status='completed',
    )
    ch3 = Chapter(
        volume_id=volume1.id, chapter_number=3, title='第三章 落星镇',
        outline='林渊随苏晚下山赶集，在摊位遇见断剑，瞎眼老妇对他露出诡异的笑。',
        content=CHAPTER_3_CONTENT,
        detailed_summary='林渊随苏晚下山，在落星镇集市遇见一把断剑，断剑对他有所感应，摊主瞎眼老妇朝他微笑。',
        medium_summary='集市断剑与瞎眼老妇。',
        condensed_summary='断剑认主，老妇微笑。',
        cliffhanger='没有眼睛的老妇，朝着他笑了。',
        status='completed',
    )
    ch4 = Chapter(
        volume_id=volume2.id, chapter_number=1, title='第一章 空屋',
        outline=VOLUME_2_CHAPTER_1_OUTLINE,
        content='', status='outline',
    )
    db.session.add_all([ch1, ch2, ch3, ch4])
    db.session.flush()

    # ---------- 角色 ----------
    c_lin = Character(
        novel_id=novel.id, name='林渊', alias='废灵根', gender='male', age=16,
        appearance='清瘦，眉骨有一道旧疤，常年穿洗得发白的青布衫。',
        personality='沉默、执拗，被羞辱时不辩解，记性极好。',
        background='落星镇人，母亲早逝，父亲身份不明。',
        abilities='暂无修为，对星象与旧物有异常感应。',
        current_status='灰袍老人记名弟子，居于后山竹屋。',
        importance=10, is_alive=True,
        first_appearance_chapter=1, last_appearance_chapter=3,
        notes='主角。断剑与青铜罗盘的关键持有者。',
    )
    c_su = Character(
        novel_id=novel.id, name='苏晚', alias='', gender='female', age=18,
        appearance='束高马尾，惯穿短打，左腕缠着褪色的红绳。',
        personality='利落、护短，说话直。',
        background='早林渊两年入门，是灰袍老人唯一承认的弟子。',
        abilities='引气三层，擅长短刃与身法。',
        current_status='奉师命带林渊下山历练。',
        importance=8, is_alive=True,
        first_appearance_chapter=3, last_appearance_chapter=3,
    )
    c_old = Character(
        novel_id=novel.id, name='灰袍老人', alias='后山那位', gender='male', age=0,
        appearance='灰袍覆身，枯瘦，笑起来像破风箱。',
        personality='散漫、古怪，偶尔一句话点破天机。',
        background='来历不明，宗门执事堂对其讳莫如深。',
        abilities='深不可测，至少窥境以上。',
        current_status='第二卷开头失踪。',
        importance=9, is_alive=False,
        first_appearance_chapter=1, last_appearance_chapter=2,
        notes='失踪而非确认死亡，is_alive 置 false 用于前端展示「已故/失踪」样式。',
    )
    c_chen = Character(
        novel_id=novel.id, name='陈牧', alias='外门大师兄', gender='male', age=20,
        appearance='锦袍玉冠，惯于负手而立。',
        personality='自负，睚眦必报。',
        background='外门执事之子。',
        abilities='引气五层。',
        current_status='因林渊被老人收徒而心生嫉恨。',
        importance=6, is_alive=True,
        first_appearance_chapter=1, last_appearance_chapter=1,
    )
    db.session.add_all([c_lin, c_su, c_old, c_chen])
    db.session.flush()

    db.session.add_all([
        CharacterRelationship(
            novel_id=novel.id, character_a_id=c_old.id, character_b_id=c_lin.id,
            relationship_type='师徒', description='老人当众收林渊为徒，但未行正式拜师礼。',
            started_at_chapter=1),
        CharacterRelationship(
            novel_id=novel.id, character_a_id=c_su.id, character_b_id=c_lin.id,
            relationship_type='同门', description='苏晚奉命照看林渊，态度从嫌弃转为护短。',
            started_at_chapter=3),
        CharacterRelationship(
            novel_id=novel.id, character_a_id=c_chen.id, character_b_id=c_lin.id,
            relationship_type='敌对', description='陈牧视林渊为羞辱，暗中针对。',
            started_at_chapter=1),
    ])

    # ---------- 角色状态快照 ----------
    db.session.add_all([
        CharacterStateSnapshot(
            character_id=c_lin.id, chapter_id=ch3.id,
            state=json.dumps({'修为': '无', '伤势': '无', '情绪': '警觉'}, ensure_ascii=False),
            location='落星镇集市',
            relationships_change=json.dumps({'苏晚': '信任度+1'}, ensure_ascii=False),
            items=json.dumps(['断剑'], ensure_ascii=False),
            notes='断剑对其产生感应'),
        CharacterStateSnapshot(
            character_id=c_su.id, chapter_id=ch3.id,
            state=json.dumps({'修为': '引气三层', '伤势': '无', '情绪': '戒备'}, ensure_ascii=False),
            location='落星镇集市',
            relationships_change=json.dumps({'林渊': '从嫌弃到护短'}, ensure_ascii=False),
            items=json.dumps(['短刃'], ensure_ascii=False),
            notes=''),
    ])

    # ---------- 物品 ----------
    db.session.add_all([
        Item(novel_id=novel.id, name='青铜罗盘', description='巴掌大小，盘面刻星纹，指针始终指向北方。',
             owner_id=c_lin.id, acquired_at_chapter=2, notes='来源未知'),
        Item(novel_id=novel.id, name='断剑', description='只有半截，锈迹斑斑，靠近林渊时会轻微震动。',
             owner_id=None, acquired_at_chapter=3, notes='尚在落星镇摊位'),
        Item(novel_id=novel.id, name='洗白的青布衫', description='母亲留下的最后一件东西，袖口磨出毛边。',
             owner_id=c_lin.id, acquired_at_chapter=1),
    ])

    # ---------- 记忆项 ----------
    mem1 = MemoryItem(
        novel_id=novel.id, memory_type='setting', subject='星海之变',
        content='三千年前星海倾覆，星辰熄灭过半，九州由此灵气复苏。',
        importance=9, last_updated_chapter=2)
    mem2 = MemoryItem(
        novel_id=novel.id, memory_type='character', subject='林渊身世',
        content='母亲早逝，父亲身份不明；老人似乎知道内情，但只说了一半。',
        importance=10, last_updated_chapter=1)
    db.session.add_all([mem1, mem2])
    db.session.flush()
    db.session.add_all([
        ChapterMemoryRef(chapter_id=ch1.id, memory_item_id=mem2.id, ref_type='mentioned'),
        ChapterMemoryRef(chapter_id=ch2.id, memory_item_id=mem1.id, ref_type='revealed'),
    ])

    # ---------- 摘要 ----------
    db.session.add_all([
        GroupSummary(volume_id=volume1.id, start_chapter=1, end_chapter=3,
                     summary='林渊入宗门、拜师、下山初遇断剑，三章完成「被弃—被拾—初遇奇物」的铺垫。'),
        VolumeSummary(
            volume_id=volume1.id,
            summary='第一卷讲林渊从被宗门抛弃到被灰袍老人收留，并在落星镇初次接触断剑与星图。',
            key_events=json.dumps(['测灵大典', '竹屋晒书', '落星镇断剑'], ensure_ascii=False),
            character_arcs=json.dumps(
                {'林渊': '从自卑到沉默的坚持', '苏晚': '从嫌弃到护短'}, ensure_ascii=False)),
    ])

    # ---------- 重大事件 ----------
    db.session.add_all([
        MajorEvent(novel_id=novel.id, chapter_id=ch1.id, chapter_number=1,
                   event_type='discovery', title='废灵根现世',
                   description='林渊在测灵大典被测出废灵根，本应被逐出山门。',
                   involved_characters=json.dumps([c_lin.id, c_chen.id]), significance=8),
        MajorEvent(novel_id=novel.id, chapter_id=ch1.id, chapter_number=1,
                   event_type='alliance', title='灰袍老人收徒',
                   description='老人当众开口要人，林渊得以留下。',
                   involved_characters=json.dumps([c_lin.id, c_old.id]), significance=10),
        MajorEvent(novel_id=novel.id, chapter_id=ch3.id, chapter_number=3,
                   event_type='discovery', title='断剑感应',
                   description='落星镇集市上，断剑对林渊产生感应。',
                   involved_characters=json.dumps([c_lin.id, c_su.id]), significance=7),
    ])

    # ---------- 伏笔：覆盖三种状态 ----------
    fs_pending = Foreshadowing(
        novel_id=novel.id, chapter_id=ch1.id, buried_chapter_number=1,
        description='灰袍老人为何在众人嘲笑时看中废灵根林渊',
        importance='critical', status='pending', expected_resolve_chapter=40,
        related_character_ids=json.dumps([c_lin.id, c_old.id]), notes='主线核心伏笔')
    fs_filled = Foreshadowing(
        novel_id=novel.id, chapter_id=ch2.id, buried_chapter_number=2,
        description='旧书夹层中的半张残纸「星海将倾，罗盘指北」',
        importance='critical', status='filled', resolved_chapter_number=3,
        related_character_ids=json.dumps([c_lin.id]), notes='第三章以断剑呼应')
    fs_abandoned = Foreshadowing(
        novel_id=novel.id, chapter_id=ch3.id, buried_chapter_number=3,
        description='瞎眼老妇为何对林渊微笑，她的眼睛去了哪里',
        importance='normal', status='abandoned', expected_resolve_chapter=25,
        related_character_ids=json.dumps([c_lin.id]), notes='支线暂缓')
    db.session.add_all([fs_pending, fs_filled, fs_abandoned])
    db.session.flush()

    # ---------- 章节版本 ----------
    db.session.add(ChapterVersion(
        chapter_id=ch1.id, volume_id=volume1.id, version_number=1,
        title='第一章 测灵（初稿）',
        outline='初稿只有测灵与嘲笑，没有老人出场。',
        content=_para('雨下了三天。', '林渊走上石阶，被测出废灵根，独自走下。'),
        detailed_summary='初稿：林渊被测出废灵根后离开。',
        condensed_summary='废灵根少年离山。',
        cliffhanger='',
        operation='modify', chapter_number=1,
        created_at=now - timedelta(days=3)))

    # ---------- 生成任务：覆盖三种前端展示状态 ----------
    task_done = GenerationTask(novel_id=novel.id, volume_id=volume1.id, task_type='volume',
                               status='completed', current_step='summary', progress=100,
                               model='qwen2.5:7b', created_at=now - timedelta(days=5))
    task_paused = GenerationTask(novel_id=novel.id, volume_id=volume2.id, task_type='volume',
                                 status='paused', current_step='chapter_outlines', progress=42,
                                 model='qwen2.5:7b', created_at=now - timedelta(hours=6))
    task_failed = GenerationTask(novel_id=novel.id, volume_id=volume2.id, task_type='volume',
                                 status='failed', current_step='content', progress=-1,
                                 model='deepseek-r1:7b', created_at=now - timedelta(hours=2))
    db.session.add_all([task_done, task_paused, task_failed])
    db.session.flush()

    # ---------- 阅读进度 ----------
    db.session.add(ReadingProgress(novel_id=novel.id, chapter_id=ch2.id, paragraph_position=5))

    # ---------- 小说二：轻量数据，用于列表 / 空态联调 ----------
    novel2 = Novel(
        title=f'{DEMO_PREFIX}都市夜行者',
        setting='现代都市，异能潜伏于地铁末班车之后。',
        global_summary='一部尚未展开的都市异能小说，仅用于前端列表与空态联调。',
    )
    db.session.add(novel2)
    db.session.flush()

    volume2_1 = Volume(novel_id=novel2.id, volume_number=1, title='第一卷 末班车',
                       summary='尚未生成卷纲。', status='draft')
    db.session.add(volume2_1)
    db.session.flush()

    ch_n2 = Chapter(volume_id=volume2_1.id, chapter_number=1, title='第一章 空章',
                    outline='', content='', status='draft')
    db.session.add(ch_n2)

    db.session.commit()

    return {
        'novels': [
            {'id': novel.id, 'title': novel.title,
             'volumes': [{'id': volume1.id, 'volume_number': 1},
                         {'id': volume2.id, 'volume_number': 2}],
             'chapters': [
                 {'id': ch1.id, 'volume_id': volume1.id, 'chapter_number': 1, 'status': 'completed'},
                 {'id': ch2.id, 'volume_id': volume1.id, 'chapter_number': 2, 'status': 'completed'},
                 {'id': ch3.id, 'volume_id': volume1.id, 'chapter_number': 3, 'status': 'completed'},
                 {'id': ch4.id, 'volume_id': volume2.id, 'chapter_number': 1, 'status': 'outline'},
             ],
             'characters': [{'id': c_lin.id, 'name': '林渊'},
                            {'id': c_su.id, 'name': '苏晚'},
                            {'id': c_old.id, 'name': '灰袍老人'},
                            {'id': c_chen.id, 'name': '陈牧'}],
             'generation_tasks': [
                 {'id': task_done.id, 'status': 'completed'},
                 {'id': task_paused.id, 'status': 'paused'},
                 {'id': task_failed.id, 'status': 'failed'},
             ],
             'foreshadows': [
                 {'id': fs_pending.id, 'status': 'pending'},
                 {'id': fs_filled.id, 'status': 'filled'},
                 {'id': fs_abandoned.id, 'status': 'abandoned'},
             ]},
            {'id': novel2.id, 'title': novel2.title,
             'volumes': [{'id': volume2_1.id, 'volume_number': 1}],
             'chapters': [{'id': ch_n2.id, 'volume_id': volume2_1.id,
                           'chapter_number': 1, 'status': 'draft'}]},
        ]
    }


def main():
    import argparse

    parser = argparse.ArgumentParser(description='演示数据脚本')
    parser.add_argument('--purge-only', action='store_true',
                        help='只清理【演示】数据，不重新写入')
    args = parser.parse_args()

    app = create_app({'TESTING': True})
    with app.app_context():
        removed = purge_demo_data()
        if args.purge_only:
            print(f'已清理演示小说 {removed} 本')
            return
        summary = seed()
    print(f'已清理演示小说 {removed} 本')
    print('演示数据已写入，关键 ID 如下：')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
