"""灵感生成：把榜单题材转成可直接开书的创意方向。

纯规则拼装，不使用模型；相同题材 + 相同 seed 输出完全一致，
便于前端「换一批」与测试复现。
"""
import hashlib

from services.genre_service import GENRE_MAP

DEFAULT_COUNT = 3
MAX_COUNT = 6
TITLE_PATTERNS = ('{a}{b}', '{a}·{b}', '{a}{b}录')

GENRE_SEEDS = {
    'xuanhuan': {
        'title_parts': ['焚天', '归墟', '万道', '残经'],
        'premises': [
            {
                'role': '被宗门判定为废脉的外门弟子',
                'hook': '所有人都说他的经脉是废的，只有那柄断剑在夜里唤他名字。',
                'conflict': '必须在宗门存亡与个人突破之间二选一',
                'opening': '外门演武场上，他当众被打断经脉，却听见体内传来第二道心跳。',
            },
            {
                'role': '靠修补功法残页讨生活的散修',
                'hook': '他靠倒卖天材地宝为生，却拍下了一份写着自己死期的榜单。',
                'conflict': '越级夺宝后，被整个家族势力追杀',
                'opening': '拍卖行最后一槌落下，他发现自己买下的是一枚还活着的眼珠。',
            },
            {
                'role': '守着祖传断剑的边城少年',
                'hook': '宗门大比前夜，他偷学的禁术在体内苏醒。',
                'conflict': '为救人暴露底牌，从此再无法隐藏实力',
                'opening': '师尊失踪第七天，宗门把罪名扣在了他头上。',
            },
        ],
        'tags': ['宗门博弈', '越级战斗', '天材地宝'],
    },
    'xianxia': {
        'title_parts': ['问剑', '青云', '长生', '渡劫'],
        'premises': [
            {
                'role': '替师尊守剑冢百年的记名弟子',
                'hook': '他替师门守了百年剑冢，直到其中一柄剑开口喊他师兄。',
                'conflict': '复仇与道心之间只能选一个',
                'opening': '剑冢深处传来第三声剑鸣，而门规里只记着两声。',
            },
            {
                'role': '被逐出师门的药童',
                'hook': '所有人都当他是炉鼎，只有天劫在等他渡。',
                'conflict': '为救同门必须折损自身寿元',
                'opening': '渡劫台上，他的影子先一步结了丹。',
            },
            {
                'role': '灵根残缺却听得懂剑鸣的少年',
                'hook': '师门覆灭那夜，他在灰烬里捡到一枚还在跳动的金丹。',
                'conflict': '发现师门覆灭的真相与最敬重的人有关',
                'opening': '山门被踏平那天，他正在后山给一株草浇水。',
            },
        ],
        'tags': ['境界代价', '师门因果', '法宝丹药'],
    },
    'dushi': {
        'title_parts': ['霓虹', '深巷', '夜班', '浮城'],
        'premises': [
            {
                'role': '替人顶班的夜班保安',
                'hook': '他每天凌晨三点巡楼，直到18层出现了一扇不该存在的门。',
                'conflict': '揭开真相就要失去现在唯一的工作',
                'opening': '凌晨三点，18层的灯自己亮了。',
            },
            {
                'role': '被裁员后接手便利店的中年人',
                'hook': '裁员通知发下来的同一天，他收到一条来自十年后的短信。',
                'conflict': '在家人安全与职业底线之间选择',
                'opening': '他在解约合同背面看见自己的笔迹。',
            },
            {
                'role': '白天送外卖、晚上写代码的年轻人',
                'hook': '便利店的监控里，每晚都多出一个不属于任何人的背影。',
                'conflict': '旧同事的背叛让他成为唯一嫌疑人',
                'opening': '外卖送到第99单，开门的是十年前的自己。',
            },
        ],
        'tags': ['现实职业细节', '隐藏身份', '金钱与人情博弈'],
    },
    'kehuan': {
        'title_parts': ['群星', '零号', '折跃', '静默'],
        'premises': [
            {
                'role': '负责清理废弃空间站的维修工',
                'hook': '全舰休眠三百年后，只有他的舱门被从外面打开。',
                'conflict': '为了全船人必须放弃唯一的返航机会',
                'opening': '空间站的氧气还剩72小时，而求救信号来自已死的队友。',
            },
            {
                'role': '最后一名人类舰长',
                'hook': '地球发来的最后一条讯息只有四个字：不要回来。',
                'conflict': '揭开真相意味着亲手毁掉人类最后的殖民地',
                'opening': '折跃结束后，舷窗外出现了两个地球。',
            },
            {
                'role': '靠拆解外星残骸为生的拾荒者',
                'hook': '他发现自己的记忆每隔七天被重写一次。',
                'conflict': '在服从指令与拯救同伴之间抉择',
                'opening': '他醒来时，维修日志上多了一段自己没写过的记录。',
            },
        ],
        'tags': ['自洽科技规则', '技术代价', '社会结构变化'],
    },
    'xuanyi': {
        'title_parts': ['雾锁', '回声', '第七', '暗巷'],
        'premises': [
            {
                'role': '被停职的刑警',
                'hook': '案发现场的指纹，属于三年前已经下葬的人。',
                'conflict': '继续查下去会牵连唯一的亲人',
                'opening': '凌晨四点，派出所接到一个报警电话，来电人是死者本人。',
            },
            {
                'role': '接手父亲旧案的档案员',
                'hook': '父亲留下的案卷里，最后一页写着他的名字。',
                'conflict': '证据指向自己最信任的搭档',
                'opening': '他翻开旧案卷，发现第37页被人撕走又粘回。',
            },
            {
                'role': '在小城开打印店的目击者',
                'hook': '每个死者口袋里都放着一张他店里的打印小票。',
                'conflict': '必须在真凶再次动手前破解时间线',
                'opening': '监控里，凶手离开现场时穿着一件还没上市的外套。',
            },
        ],
        'tags': ['线索与误导', '时间线诡计', '嫌疑人动机'],
    },
    'kongbu': {
        'title_parts': ['夜谈', '旧楼', '禁地', '空屋'],
        'premises': [
            {
                'role': '临时接手的夜班护工',
                'hook': '楼里明明只住了三户人，电梯却每晚停四次。',
                'conflict': '遵守规则会被困住，打破规则会招来更可怕的东西',
                'opening': '第一晚，护工站的登记本上多出一行陌生字迹。',
            },
            {
                'role': '搬进老楼第七天的租客',
                'hook': '村里的老人反复叮嘱：听见敲门声，不要回答。',
                'conflict': '救出同伴意味着打开被封印的门',
                'opening': '他在楼道数到第九级台阶时，脚下变成了十三级。',
            },
            {
                'role': '负责给山村送信的邮递员',
                'hook': '他负责送信的地址，在地图上是一片空白。',
                'conflict': '必须在黎明前找到规则里的唯一漏洞',
                'opening': '信封上的收件人，正是他自己。',
            },
        ],
        'tags': ['生存规则', '未知威胁', '环境细节'],
    },
    'lishi': {
        'title_parts': ['长安', '孤城', '风起', '山河'],
        'premises': [
            {
                'role': '被贬到边城的年轻御史',
                'hook': '他查清了一桩贪墨案，却发现奏折上先写着自己的名字。',
                'conflict': '保百姓还是保军令',
                'opening': '开城门的号角吹响时，他看见城下只有一个人。',
            },
            {
                'role': '替父从军的乡野少年',
                'hook': '边城只剩三天粮草，而援军的旗号迟迟不现。',
                'conflict': '在家族与朝廷之间做出选择',
                'opening': '粮仓账册最后一页，写着当朝宰相的名字。',
            },
            {
                'role': '掌管粮仓的落魄书吏',
                'hook': '先帝遗诏被篡改，只有他这个抄书匠记得原文。',
                'conflict': '查出真凶会动摇整座城的根基',
                'opening': '他跪在雪里接旨，抬头时认出了宣旨的太监。',
            },
        ],
        'tags': ['官僚制度', '战争后勤', '权谋博弈'],
    },
    'youxi': {
        'title_parts': ['深渊', '副本', '拾荒', '满级'],
        'premises': [
            {
                'role': '专门倒卖副本攻略的小商人',
                'hook': '他靠卖攻略为生，直到发现自己写错了最后一个 Boss 的打法。',
                'conflict': '通关必须牺牲队友的存档',
                'opening': '副本加载到99%停住，系统提示他已是本关 Boss。',
            },
            {
                'role': '被系统判定为 NPC 的玩家',
                'hook': '他死后没有复活，而是变成了新手村的一个 NPC。',
                'conflict': '在排行榜第一与朋友之间选择',
                'opening': '登录界面多出一行小字：本服无法退出。',
            },
            {
                'role': '全服唯一没有职业的角色',
                'hook': '系统更新后，所有玩家的等级归零，只有他保留着满级面板。',
                'conflict': '发现游戏规则正在吞噬现实玩家',
                'opening': '公会仓库里出现了还没上线的道具。',
            },
        ],
        'tags': ['副本机制', '玩家博弈', '职业与技能'],
    },
    'wuxian': {
        'title_parts': ['轮回', '编号', '第十', '终局'],
        'premises': [
            {
                'role': '死在第一场副本的新人',
                'hook': '他死过一次，却在下一轮副本里遇见了另一个自己。',
                'conflict': '救队友需要放弃唯一一次兑换机会',
                'opening': '倒计时归零，他睁眼站在一间没有门的房间里。',
            },
            {
                'role': '靠倒卖情报活到第十轮的老手',
                'hook': '系统给每个人发了任务，只有他的任务是空白。',
                'conflict': '必须在规则漏洞与团队信任间选择',
                'opening': '兑换商店第一次上架了活人。',
            },
            {
                'role': '被强行拉进空间的普通上班族',
                'hook': '每通关一次，他就忘掉一个现实中的人。',
                'conflict': '发现通关条件指向队友的死亡',
                'opening': '副本结算时，系统把他的名字划掉了。',
            },
        ],
        'tags': ['副本规则', '积分兑换', '队友博弈'],
    },
    'yanqing': {
        'title_parts': ['晚风', '春信', '迟来', '旧约'],
        'premises': [
            {
                'role': '刚结束一段长跑的插画师',
                'hook': '她和前任的婚礼请柬，是同一天送到两人手里的。',
                'conflict': '坦白心意可能失去现在安稳的合作关系',
                'opening': '雨夜，他把伞塞给她，自己转身走进雨里。',
            },
            {
                'role': '回到小城接手咖啡馆的女生',
                'hook': '他每天在固定时段点一杯不加糖的咖啡，从不说话。',
                'conflict': '在事业机会与陪伴之间选择',
                'opening': '咖啡馆打烊前，最后一杯咖啡被端到了她面前。',
            },
            {
                'role': '把心事写进电台稿的夜班主播',
                'hook': '十年后重逢，她成了他的甲方。',
                'conflict': '旧误会的真相会让两个人重新受伤',
                'opening': '电台热线里，听众讲的故事和她的经历一字不差。',
            },
        ],
        'tags': ['关系推进', '心理变化', '生活细节'],
    },
    'wuxia': {
        'title_parts': ['刀行', '江湖', '孤鸿', '断刃'],
        'premises': [
            {
                'role': '被灭门的镖局少镖头',
                'hook': '他押的最后一趟镖，箱子里装的是一封遗书。',
                'conflict': '复仇会毁掉师父留下的最后一点名声',
                'opening': '镖车走到断魂崖，护镖的六个人只剩他一个。',
            },
            {
                'role': '只接杀贪官生意的女刺客',
                'hook': '她接下刺杀名单，第一个名字是自己的师父。',
                'conflict': '在门派旧怨与无辜者性命之间选择',
                'opening': '刀还没出鞘，对手先跪下叫出了她父亲的名字。',
            },
            {
                'role': '守着一间破茶馆的退隐刀客',
                'hook': '茶馆来了个客人，点了一杯二十年前才有的茶。',
                'conflict': '查出灭门真相后发现凶手是恩人',
                'opening': '茶客放下碎银，说这杯茶是替死人喝的。',
            },
        ],
        'tags': ['江湖规矩', '师门恩怨', '武功招式'],
    },
    'qihuan': {
        'title_parts': ['龙脊', '霜冠', '灰烬', '星陨'],
        'premises': [
            {
                'role': '被逐出法师塔的学徒',
                'hook': '魔法失效的第七天，他发现自己成了唯一的施法者。',
                'conflict': '拯救王国需要交出唯一的魔法源',
                'opening': '霜冠城的钟敲了十三下，所有法师同时失去法力。',
            },
            {
                'role': '守着最后一头龙的牧龙人',
                'hook': '王国的龙已经死绝，只有他听得见龙吟。',
                'conflict': '在血统与立场之间选择',
                'opening': '他剖开最后一头龙的尸体，里面躺着一枚还在跳动的卵。',
            },
            {
                'role': '混血精灵佣兵',
                'hook': '他被逐出法师塔，只因预言里出现的是他的名字。',
                'conflict': '发现预言中的灾祸由自己引发',
                'opening': '灰烬荒原上，第一朵魔法花在他脚下开放。',
            },
        ],
        'tags': ['魔法体系', '种族关系', '王国政治'],
    },
    'tongren': {
        'title_parts': ['归途', '旧梦', '余烬', '新章'],
        'premises': [
            {
                'role': '原作结局后独自留在废墟里的配角',
                'hook': '原作完结三年后，他在主角的墓碑前听见熟悉的口哨。',
                'conflict': '改变原作关键节点会让自己消失',
                'opening': '故事终章的那场雨，下了整整三年还没停。',
            },
            {
                'role': '被卷入原作时间线的普通人',
                'hook': '她穿进原作第一天，就撞见了本该在终章死去的角色。',
                'conflict': '在守护原作人物与改写悲剧之间选择',
                'opening': '他推开原作里从未打开过的那扇门。',
            },
            {
                'role': '原作反派的旧部',
                'hook': '所有人都以为故事结束了，只有他还在收拾残局。',
                'conflict': '发现原作世界正在被另一种叙事侵蚀',
                'opening': '角色名册上，多出了一个不属于原作的姓名。',
            },
        ],
        'tags': ['原作世界观', '名场面致敬', '原创剧情'],
    },
}


def _index(key, size, offset=0):
    """由稳定哈希得到下标，保证相同输入永远得到相同结果"""
    digest = hashlib.sha256(key.encode('utf-8')).hexdigest()
    return (int(digest[:8], 16) + offset) % size


def _pick(options, key, offset=0):
    return options[_index(key, len(options), offset)]


def _pick_tags(pool, key):
    """从题材元素与不重复的两个标签中取两个，保证不重复"""
    first = _index(key + ':tag1', len(pool))
    second = _index(key + ':tag2', len(pool) - 1)
    if second >= first:
        second += 1
    return [pool[first], pool[second]]


def build_inspirations(genre, seed=0, count=DEFAULT_COUNT):
    """生成指定题材的创意方向卡片；题材与 seed 固定时输出完全一致"""
    genre = (genre or '').strip()
    if genre not in GENRE_MAP:
        raise ValueError('未知题材')
    seeds = GENRE_SEEDS.get(genre)
    if not seeds:
        raise ValueError('该题材暂不支持灵感生成')
    try:
        count = max(1, min(int(count), MAX_COUNT))
        seed = int(seed)
    except (TypeError, ValueError):
        raise ValueError('灵感参数格式错误')

    info = GENRE_MAP[genre]
    tag_pool = list(dict.fromkeys(list(info['elements']) + list(seeds['tags'])))
    premises = seeds['premises']
    parts = seeds['title_parts']
    batch = f'{genre}:{seed}'
    base_premise = _index(batch + ':premise', len(premises))
    base_title_a = _index(batch + ':title-a', len(parts))
    base_title_b = _index(batch + ':title-b', len(parts))
    cards = []
    for i in range(count):
        key = f'{batch}:{i}'
        premise = premises[(base_premise + i) % len(premises)]
        pattern = _pick(TITLE_PATTERNS, key + ':pattern')
        first = parts[(base_title_a + i) % len(parts)]
        second = parts[(base_title_b + 2 * i + 1) % len(parts)]
        if first == second:
            second = parts[(base_title_b + 2 * i + 2) % len(parts)]
        cards.append({
            'title': pattern.format(a=first, b=second),
            'role': premise['role'],
            'hook': premise['hook'],
            'conflict': premise['conflict'],
            'opening': premise['opening'],
            'tags': _pick_tags(tag_pool, key),
            'pace': info['pace'],
            'genre': genre,
            'genre_name': info['name'],
        })
    return {'genre': genre, 'genre_name': info['name'], 'seed': seed, 'cards': cards}
