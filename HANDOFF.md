# 小说工坊（NovelWriter）交接说明

> 最后更新：2026-12-05（v0.5.0 全链路质量与稳定性优化）
> 阅读对象：下一位接手此项目的开发者 / 未来的自己
> 目的：用最短时间说清「这是什么、做到哪了、接下来干什么、踩过哪些坑」。

---

## 〇、变更记录（最新在上）

### v0.6.0（2026-12-05）长篇规模可配置：支持百万字
此前系统体量稳定在 40-60 万字，根因是三处硬约束叠加：总纲提示词写死「10-20 卷」、
分卷默认 12 卷（上限 30）、每卷默认约 12 章。要写百万字只能手动加卷。

**新增「全书目标字数」**
- 复用了 Novel 已有的 `target_words` 字段（无需数据库迁移）：短篇仍表示短篇目标字数，
  长篇现在表示**全书目标字数**，默认约 100 万。
- 新增 `services/scale_service.py`：`long_scale()` 按「单章约 2700 字、每卷约 16 章」
  把目标字数换算成总章数 / 卷数 / 每卷章数。100 万字 → 约 370 章、23 卷、每卷 16 章。
- 总纲生成追加 `outline_scale_block`：按目标规模要求模型规划足够卷数与 key_nodes，
  追加在模板之后，即使激活的 Skill 模板是旧版也生效。
- 分卷规划追加 `plan_scale_block`，且未显式指定卷数时按目标字数自动推导；上限提到 40 卷。
- 前端：新建长篇可填「全书目标字数」（默认 100 万）；卷管理页的「目标卷数」默认值按该字数自动推导，上限 40。

**验证**
- `venv\Scripts\python.exe -m pytest`：167 个测试全部通过（新增 scale_service 4 个）。
- 前端 `npm run build` 通过。

### v0.5.0（2026-12-05）全链路质量与稳定性优化
对「用户想法 → 总纲 → 卷纲 → 章纲 → 正文」整条链路做了检查与加固，
用真实数据（小说《鬼鬼鬼》第 1 卷 20 章）量化验证了质量问题并逐一修复。

**稳定性修复**
- `services/remote_ai_service.py`：远程请求增加最多 3 次退避重试（连接重置/读超时/5xx），
  修复「修改建议偶发连接被重置，重试才成功」的网络波动问题；超时从 60s 提到 120s。
- `agents/foreshadow_agent.py`：伏笔提取改用 `lenient=True`，远程模型返回的条目缺
  `description` 时不再整批判失败抛错，改为自行捞取可用描述，捞不到就当「本章无伏笔」，
  不再出现「伏笔后处理失败（不影响正文）」的噪声警告。
- `services/pipeline_service.py`：清理重复的 `import threading`。
- `services/summary_compression.py` + `agents/content_agent.py`：新增
  `refresh_volume_summary_if_complete`，正文生成后处理自动重算卷摘要（仅在整卷写完时触发一次）。

**内容质量优化**（均已加单元测试，163 个测试全绿）
- **章纲去重（根因修复）**：旧逻辑拿新章 `core_event` 去比旧章整段可读 `outline`，
  短句被长文本稀释，导致第 3/4/7 章核心事件 12 字重合 79%~100% 全部漏判。
  现改为「核心事件 vs 核心事件」精确比对，并新增 12 字字符切片重合率 ≥40% 判重，
  换皮重写（只替换几个字）也能抓到。已用真实数据验证：ch3↔ch4↔ch7 两两判重。
- **开头句式去模板化**：《鬼鬼鬼》20 章里 ≥10 章以「林默没…」起手。新增
  `_opening_too_similar`：跨章开头前 6 字相同 / 位置高度重合 / 共用「主角名+没(有)」
  否定句式骨架（如「林默没等」「林默没回头」「林默没有退」共享骨架「林默没」）即判雷同，
  首段生成时带「禁用开头清单 + 换开场方式」指令重试，提示词里也加了开头多样性硬约束。
- **章末钩子多样性**：`_gen_cliffhanger` 接收最近 3 章钩子，禁止与最近钩子雷同；
  连续 2 章用了倒计时/数字型钩子（分钟/第X声/指针/刻度等）时，本章强制换类型并最多重试 2 次。
- **长度上限强制**：旧代码只强制下限（2500 字），`TARGET_MAX=3400` 从未生效，出现过单章 4282 字。
  现收紧续写预算（`room_to_max` 限制最后一段别顶过上限），并在收尾时若正文超
  `TARGET_MAX×1.08` 则调用一次模型压缩到目标区间，压缩失败则保留原文——绝不损坏已生成正文。

**验证**
- `backend/` 下 `venv\Scripts\python.exe -m pytest`：163 个测试全部通过。
- `backend/scripts/analyze_quality.py`：真实数据质量分析脚本（量化章纲重复/开头模板化/钩子多样性/长度）。
- `backend/scripts/smoke_quality.py`：端到端真实生成冒烟，预置 2 章模板化开头+倒计时钩子，
  生成第 3 章验证三条新防线不报错且生效。

### v0.4.0 及更早
见各 commit：灵感榜单、远程 API、Skill 分发、AI 味检测、跨章去重、整卷流水线修复等。

---

## 一、项目是什么

一个本地运行的 AI 长篇小说创作系统：用户给一句话灵感，系统自动完成「总纲 → 分卷 → 章纲 → 逐章正文」，并提供角色卡、伏笔管理、AI 腔检测、远程 API 切换、灵感榜单等辅助功能。

技术栈：
- 后端：Python 3.12 + Flask + SQLAlchemy + MySQL
- 前端：Vue 3 + Vite + Element Plus
- AI：本地 Ollama（默认 qwen2.5:7b），可切换远程 OpenAI 兼容接口
- 缓存：磁盘缓存（deterministic），同 prompt 同模型同参数必返回同一结果

---

## 二、当前进度

✅ 长篇主线全链路跑通：新建小说 → 总纲 → 分卷草稿 → 确认卷纲 → 生成章纲 → 逐章正文
✅ 长篇规模可配置：全书目标字数（默认约 100 万）驱动卷数与每卷章数，支撑百万字长篇
✅ 短篇模式：单容器章节，按目标字数分段补足并加结局
✅ 正文质量护栏：跨章段落去重、跨段去重、句级去重、AI 味检测与定点重写
✅ 章纲去重：标题/核心事件重复检测（含换皮重写），批量规划重复整批拒绝
✅ 开头/钩子/长度多样性：首段开头去模板化、章末钩子类型轮换、长度上限强制压缩
✅ 角色与伏笔：角色卡自动抽取、一致性检查、伏笔提取与回收提醒
✅ 卷摘要自动重算：整卷写完（章节齐备且均有摘要）后自动刷新，无需手动点按钮
✅ 工程化：版本管理（正文/章纲/Skill 均可回滚）、文件锁防并发、断点续跑（Pipeline）
✅ 远程 API 兼容：OpenAI 协议，模型选择、连接测试、请求退避重试；流式不支持远程
✅ 灵感榜单：多题材灵感卡片、题材趋势抓取（晋江/番茄/豆瓣）
✅ Skill 分发：写作规则可编辑、可多版本、可导入导出、生成反馈闭环

---

## 三、已知问题 / 下一步建议（按优先级）

### ✅ 已在 v0.5.0 修复
1. ~~【结构问题】章纲仍可能重复~~ → 已改为核心事件精确比对 + 12 字切片重合率判重。
2. ~~【质量】开头句式模板化~~ → 已加跨章开头相似度检测 + 否定句式骨架检测，雷同则重写。
3. ~~【质量】章末钩子全是倒计时~~ → 已加最近钩子多样性约束，连续倒计时型强制换类型。
4. ~~【质量】正文字数上限不生效~~ → 已收紧续写预算 + 超长压缩兜底，`TARGET_MAX` 真正生效。
5. ~~【稳定】远程伏笔后处理偶发失败~~ → 已用 `lenient=True` 容错，不再抛噪声错误。
6. ~~【稳定】远程修改建议偶发连接被重置~~ → 已加远程请求退避重试。
7. ~~【功能】卷摘要在正文更新后不会自动重算~~ → 正文生成后处理已接入
   `refresh_volume_summary_if_complete`：仅当「本卷章节齐备（达到 planned_chapters）
   且全部有正文与摘要」时重算一次，按章顺序写只在最后一章补全后触发，避免每章多跑一次模型调用；
   覆盖手动逐章生成、重写已完成章节等场景（流水线本就在末尾生成卷摘要，不重复触发）。

### 仍待处理
8. 【工程】本轮改动尚未提交 git。验证通过后建议提交，commit message 参考：
   `feat: 全链路质量与稳定性优化（章纲去重/开头去模板化/钩子多样性/长度上限/远程重试/卷摘要重算）`。
9. 【体验】`pytest` 退出时 loguru 报 `I/O operation on closed file`（`config._on_shutdown` 在
   stream 关闭后仍写日志）。无害，但若想干净可在 `_on_shutdown` 里先 `logger.remove()` 再清理锁。
10. 【质量】更长链路验证：目前只在单卷 20 章规模验证。建议后续用 100+ 章长篇跑一遍，
    确认开头/钩子多样性在超长篇下不衰减、伏笔回收不丢。

---

## 四、代码结构速查

```
backend/
  agents/            # 各环节生成逻辑（核心）
    outline_agent.py      # 总纲
    volume_agent.py       # 卷纲（含关键事件分配）
    chapter_agent.py      # 章纲 + 去重（_too_similar / _find_outline_conflict）
    content_agent.py      # 正文生成（最长，含开头/钩子/长度/去重/AI腔全套护栏）
    short_content_agent.py# 短篇正文
    modify_agent.py       # AI 改写
    foreshadow_agent.py   # 伏笔提取
    consistency_agent.py  # 一致性检查
    summary_agent.py      # 摘要
    schemas.py            # 各环节 JSON Schema
  services/
    ai_service.py         # 统一 AI 入口（本地/远程、JSON 校验、容错、重试）
    remote_ai_service.py  # 远程 HTTP 调用（含退避重试）
    pipeline_service.py   # 整卷流水线（卷纲→章纲→正文→摘要，后台线程）
    skill_service.py      # Skill 版本与写作规则模板（get_section）
    style_checker.py      # AI 味检测
    consistency_checker.py
    summary_compression.py
    download_service.py
    inspiration_service.py / trend_service.py / genre_service.py / cast_service.py
  routes/            # Flask 路由
  utils/
    deterministic.py      # 确定性采样（seed/options）+ 磁盘缓存
    locks.py              # 文件锁（章节/流水线防并发）
    memory.py             # 上下文记忆压缩
    version_manager.py    # 版本回滚
    helpers.py / backup.py
  tests/             # pytest（全量 159 个，`venv\Scripts\python.exe -m pytest`）
  scripts/
    analyze_quality.py     # 真实数据质量分析
    smoke_quality.py       # 端到端真实生成冒烟
    verify_stability.py / warmup_model.py
  config.py          # 配置 + db + 锁清理（_on_shutdown）
  run.py             # 入口
frontend/
  src/views/         # 页面：PipelineView / VolumeManager / ChapterEditor / ChapterReader / InspirationPage ...
  src/api/           # 接口封装
```

---

## 五、关键设计约定（改代码前必看）

1. **确定性 + 缓存**：`deterministic.build_options` 强制 temperature=0/top_p=1 并按 prompt 生成 seed，
   同输入必同输出；`ai_service` 据此做磁盘缓存。**不要在 prompt 里塞时间戳、随机数、当前章数之外的动态值**，
   否则缓存失效且结果不可复现。
2. **Skill 写作规则可被用户覆盖**：`content_agent` 里的提示词模板通过 `get_section('content.xxx')` 取，
   激活版本可能不是默认版本。v0.5.0 新增的「开头多样性」「超长压缩」「钩子多样性」约束是**在代码里
   追加**的（不依赖 section），所以即使用户改了模板也会生效；但默认模板本体未改，故无需升
   `DEFAULT_SECTIONS_VERSION`。若以后要改默认模板字符串，记得升版本号触发 `_sync_default_sections`。
3. **正文生成是增量落库**：`iter_generate_content` 每段写完就 `commit` 为 draft，全部完成才置 completed。
   客户端断开/超时不丢已生成内容。新增逻辑必须保证「失败不覆盖已有正文」。
4. **章纲去重失败会中断流水线**：`generate_chapter_outline` 重试 2 次仍重复则 `raise ValueError`，
   `pipeline_service` 会把该任务标失败。这是有意的——宁可停也不存重复垃圾。若想更稳，可在
   流水线层捕获后跳过该章让用户手动补。
5. **远程不支持流式**：`generate-content/stream` 对 `use_remote=True` 直接返回错误，前端应走普通接口。

---

## 六、启动与验证

- 启动：双击 `start.bat`（或 `cd backend && venv\Scripts\python run.py`），默认 `http://localhost:5000`。
- 前端：`cd frontend && npm run dev`。
- 测试：`cd backend && venv\Scripts\python.exe -m pytest`。
- 质量分析：`cd backend && venv\Scripts\python.exe scripts\analyze_quality.py`（分析小说 36《鬼鬼鬼》）。
- 端到端冒烟：`cd backend && venv\Scripts\python.exe scripts\smoke_quality.py`（需 ollama 在线）。
