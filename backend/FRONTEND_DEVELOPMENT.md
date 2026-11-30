# 小说创作后端 · 前端开发标准与接口文档

> 文档版本：v3（补充灵感、远程 API 配置与输出容错）
> 后端根目录：`d:\project\novel_writer\backend`
> 默认服务地址：`http://127.0.0.1:5000`
> 本文档所有接口、字段、状态值均以当前源码与实测结果为准，可直接作为前端联调依据。

---

## 1. 当前状态说明

### 1.1 本次修复内容

| 问题 | 修复结果 |
| --- | --- |
| ORM 映射启动即报错（`Item.owner` 在 many-to-one 侧配置 delete-orphan） | 已修复，所有模型可正常加载 |
| `Novel.outline` 字段不存在 | 通过 `synonym` 映射到 `global_summary`，对外仍叫 `outline` |
| `Chapter.cliffhanger` 字段不存在 | 已加字段并完成数据库迁移 |
| 小说接口 URL 双段前缀（`/api/novels/novels`） | 已统一为 `/api/novels`、`/api/novels/{id}` |
| 章节 GET/DELETE 存在重复路由、行为不一致 | 已合并为唯一 GET / DELETE，GET 同时返回阅读与编辑字段 |
| 伏笔 4 个接口 404（蓝图未导入） | 已注册，路径见第 4.7 节 |
| `error()` 参数写反导致 `code` 为字符串 | 已在 `error()` 内做归一化，并修正调用点 |
| 无 schema 的 AI 调用被强制解析 JSON（改写、悬念、一致性检查失败） | 新增 `json_mode` 分流，纯文本场景直接返回文本 |
| 流水线后台线程取不到 app 上下文 | 已捕获真实 app 对象并传入线程 |
| 流水线把「结束章号」当「章节总数」 | 已改为 `end - start + 1`，并做上限保护 |
| 正文覆盖不留版本、`medium_summary` 未保存 | 已补版本与字段持久化 |
| 备份正则不识别 `mysql+pymysql://` | 改用 SQLAlchemy `make_url` 解析 |
| `requirements.txt` 缺 `Flask-APScheduler` | 已补齐，并加入 `pytest` |
| 404/405/500 返回 HTML | 已统一返回 JSON 错误信封 |

### 1.2 已验证范围

- 自动化测试：`pytest tests`，**124 项全部通过**（临时 SQLite + AI 桩，覆盖 CRUD、边界、AI 编排、流水线、输出确定性、题材与灵感、榜单抓取、短篇流程、Skill 版本、AI 腔检测）。
- 真实环境联调：MySQL + Ollama（`qwen2.5:7b`），**12 项检查全部通过**（建书 → 总纲 → 卷纲 → 章纲 → AI 改写 → 目录 → 下载 → 异常 → 清理）。
- 真实正文生成链路另见第 8 节说明。
- 输出可复现性：相同输入重复 5 次，`qwen2.5:7b`、`qwen3:4b` 预热后偏差率均为 **0%**（详见第 10 节）。

---

## 2. 环境与技术栈

| 项 | 说明 |
| --- | --- |
| 框架 | Flask + Flask-SQLAlchemy + Flask-Migrate + Flask-CORS |
| 数据库 | MySQL（`mysql+pymysql`），默认库名 `novel_writer` |
| 本地模型 | Ollama，默认 `http://127.0.0.1:11434` |
| 启动 | `python run.py`（开发模式，默认 5000 端口） |
| 迁移 | `flask db upgrade`（`FLASK_APP=run:app`） |
| 鉴权 | **无**。当前为单用户本地应用，不携带 Token，也不校验用户归属 |

配置文件 [config.py](file:///d:/project/novel_writer/backend/config.py) 支持通过环境变量覆盖数据库与 Ollama 配置。

---

## 3. 统一响应约定

### 3.1 成功响应

```json
{ "code": 200, "msg": "success", "data": {} }
```

### 3.2 业务失败

业务失败**仍返回 HTTP 200**，前端必须读取 `body.code` 判断，不能只看 `response.ok`：

```json
{ "code": 400, "msg": "小说不存在", "data": null }
```

约定：

- `code`：数字。业务校验失败通常为 `400`；AI 相关失败为 `500`；`/api/ai/generate` 使用 `40001`、`40002`。
- `msg`：字符串，可直接展示给用户。
- `data`：失败时一般为 `null`；`delete_chapter` 拒绝删除时 `data` 为影响分析报告对象。

### 3.3 非业务异常（HTTP 状态码非 200）

| 场景 | HTTP | 响应体 |
| --- | --- | --- |
| 路由不存在 | 404 | `{"code":404,"msg":"...","data":null}` |
| 方法不允许 | 405 | `{"code":405,"msg":"...","data":null}` |
| 未捕获异常 | 500 | `{"code":500,"msg":"服务器内部错误","data":null}` |

### 3.4 唯一例外：TXT 下载

`GET /api/novels/{novel_id}/download` 成功时返回 `text/plain` 文件流（`Content-Disposition: attachment`），**不是** JSON 信封。失败（小说/卷不存在）才返回 JSON。

---

## 4. 接口清单

共 **101 个 Method + Path 操作**，无重复路由。

### 4.1 AI 基础能力（4）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/ai/models` | 获取本地 Ollama 模型名列表，`data` 为 `string[]` |
| POST | `/api/ai/test-model` | 测试模型可用性，请求 `{model}` |
| POST | `/api/ai/generate` | 通用生成，请求 `{prompt, model, system_prompt?, schema?}` |
| POST | `/api/ai/stream` | SSE 流式生成，请求 `{prompt, model, system_prompt?}`；远程模式返回 `code=400` |

`/api/ai/generate` 说明：

- 传 `schema` 时按 JSON Schema 校验；不传时按 JSON 解析。
- 缺少 `model` 返回 `code=40001`，缺少 `prompt` 返回 `code=40002`。
- 该接口用于模型自测，业务页面请优先调用下方业务接口。

### 4.2 小说（13）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/novels` | 创建小说 |
| GET | `/api/novels` | 小说列表 |
| GET | `/api/novels/{novel_id}` | 小说详情 |
| PUT | `/api/novels/{novel_id}` | 更新小说 |
| DELETE | `/api/novels/{novel_id}` | 删除小说（级联清理全部子数据） |
| POST | `/api/novels/{novel_id}/generate-outline` | AI 生成总纲 |
| POST | `/api/novels/{novel_id}/polish` | AI 润色/调整设定或总纲，请求 `{target, content, instruction, model}` |
| GET | `/api/novels/{novel_id}/outline` | 读取总纲 |
| PUT | `/api/novels/{novel_id}/outline` | 保存总纲 |
| GET | `/api/novels/{novel_id}/download` | 下载 TXT，可选 `?volume_id=` |
| GET | `/api/novels/meta/genres` | 题材库（13 个预设题材） |
| GET | `/api/novels/meta/genres/trends` | 榜单题材聚合，`?refresh=true` 强制重抓 |
| GET | `/api/novels/meta/inspirations` | 灵感卡片，`?genre=&seed=&count=` |

创建请求：

```json
{ "title": "必须非空", "outline": "可选，总纲", "setting": "可选，世界观设定" }
```

创建响应：

```json
{ "code": 200, "msg": "创建成功", "data": { "id": 1, "title": "书名" } }
```

列表项字段：`id`、`title`、`volume_count`、`chapter_count`、`created_at`。
详情字段：`id`、`title`、`outline`、`setting`、`created_at`、`updated_at`。

#### AI 生成总纲（`POST /api/novels/{novel_id}/generate-outline`）

请求 `{ "model": "qwen2.5:7b" }`，返回的是**总纲对象本身**，不是小说详情：

```json
{
  "code": 200,
  "data": {
    "main_plot": "主线脉络，200-400 字",
    "volumes": [
      {
        "volume_number": 1,
        "title": "卷名",
        "start_chapter": 1,
        "end_chapter": 10,
        "core_event": "核心事件",
        "main_enemy": "主要对手",
        "summary": "卷简介"
      }
    ],
    "character_growth": [{ "stage": 1, "description": "成长阶段" }],
    "key_nodes": [{ "node_number": 1, "description": "关键节点" }]
  }
}
```

- 生成成功后 `main_plot` 写入 `novels.global_summary`，详情接口的 `outline` 即该值。
- 结构约束：`volumes` ≥ 3、`character_growth` ≥ 5、`key_nodes` ≥ 15，`volumes[].summary` ≥ 20 字。
- 该接口**不生成书名与简介**，`title` 需在创建小说时提供。
- 结构不符返回 `code=400`，`msg` 含「模型输出不符合要求的 JSON 结构」及输出片段，便于定位。

#### 题材与灵感（`/api/novels/meta/*`）

`GET /api/novels/meta/genres/trends` 返回榜单聚合结果，`refresh=true/1` 强制重抓，否则按缓存（6 小时）返回：

```json
{
  "total_books": 120,
  "hot_genres": [
    { "key": "xuanhuan", "name": "玄幻", "count": 18, "book_count": 12, "ratio": 0.15,
      "samples": ["书名一", "书名二"], "sample_kind": "book", "platforms": ["晋江文学城"] }
  ],
  "hot_tags": [{ "name": "女强", "count": 3, "platforms": ["晋江文学城"] }],
  "books": [{ "title": "书名", "source": "晋江文学城", "rank": "月度榜", "genre": "xuanhuan", "genre_name": "玄幻" }],
  "sources": [{ "key": "jjwxc", "name": "晋江文学城", "unit": "榜", "ok": true, "count": 45, "error": "", "ranks": [] }],
  "updated_at": "2026-01-01 04:00:00",
  "next_update_at": "2026-01-02 04:00",
  "stale": false,
  "cached": false
}
```

- 来源覆盖晋江 5 个榜单（月度/季度/半年/总分/字数，每榜约 9 本）、番茄 37 个男/女频分类、豆瓣图书榜，按「来源 + 书名 + 分类」去重。
- `sample_kind=category` 表示该题材只有分类信号、没有具体书名（番茄榜单页书名是字体混淆字符，只取分类名）。
- 单榜失败不影响整体；全部失败时回退旧缓存并置 `stale=true`，无缓存时返回空列表。
- 榜单每日 04:00 刷新，服务启动时若缓存早于最近一次 04:00 会立即补更新；缓存文件为 `backend/data/trend_cache.json`。

`GET /api/novels/meta/inspirations?genre=xuanhuan&seed=0&count=3` 返回规则生成的创意卡片（不调用模型，同题材同 seed 结果完全一致）：

```json
{
  "genre": "xuanhuan",
  "genre_name": "玄幻",
  "seed": 0,
  "cards": [
    { "title": "焚天归墟", "role": "被宗门判定为废脉的外门弟子", "hook": "核心钩子",
      "conflict": "核心冲突", "opening": "开篇场景", "tags": ["宗门博弈", "越级战斗"],
      "pace": "叙事节奏", "genre": "xuanhuan", "genre_name": "玄幻" }
  ]
}
```

- `count` 默认 3，超出范围按 1–6 截断；未知题材或参数非法返回 `code=400`。
- 前端「用这个开书」通过 `sessionStorage` 把标题、题材、标签与设定带入新建小说弹窗。

### 4.3 卷（11）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/volumes/novels/{novel_id}/plan` | AI 批量规划多卷（`target_count` 默认 12），返回新建卷列表 |
| POST | `/api/volumes/novels/{novel_id}/volumes` | 手动创建卷 |
| GET | `/api/volumes/novels/{novel_id}/volumes` | 卷列表 |
| GET | `/api/volumes/{volume_id}` | 卷详情 |
| PUT | `/api/volumes/{volume_id}` | 更新卷 |
| PUT | `/api/volumes/{volume_id}/confirm` | 确认卷纲（`status=confirmed`，需先填写卷纲） |
| DELETE | `/api/volumes/{volume_id}` | 删除卷（级联章节及相关数据） |
| POST | `/api/volumes/novels/{novel_id}/volumes/{volume_number}/generate-outline` | AI 生成卷纲（会创建卷记录） |
| GET | `/api/volumes/{volume_id}/outline` | 读取卷纲 |
| PUT | `/api/volumes/{volume_id}/outline` | 保存卷纲 |
| POST | `/api/volumes/{volume_id}/compress-summary` | 生成卷级压缩摘要 |

- 手动创建卷：`{title?, summary?}`，`volume_number` 由后端自动递增，**前端不要传**。
- 列表项字段：`id`、`volume_number`、`title`、`summary`、`outline`（与 `summary` 同值，兼容旧前端）、`chapter_count`。
- 生成卷纲时若该卷号已存在，返回 `code=400`，`msg` 提示卷已存在。
- 生成卷纲返回的是**卷纲对象**（`volume_number`、`title`、`core_conflict`、`main_enemy`、`key_events`、`start_chapter`、`end_chapter`、`protagonist_change`、`cliffhanger`），**不含卷 ID**；需要 ID 时再调用卷列表接口按 `volume_number` 匹配。

### 4.4 章节（33）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/chapters/volumes/{volume_id}/chapters` | 手动创建章节 |
| GET | `/api/chapters/volumes/{volume_id}/chapters` | 卷内章节列表 |
| GET | `/api/chapters/{chapter_id}` | 章节详情（阅读 + 编辑字段） |
| PUT | `/api/chapters/{chapter_id}` | 更新章节 |
| DELETE | `/api/chapters/{chapter_id}` | 安全删除，可选 `?force=true` |
| GET | `/api/chapters/volumes/{volume_id}/chapters/{chapter_number}` | 按卷+章号读取 |
| GET | `/api/chapters/{chapter_id}/paginated` | 段落分页阅读，`?page=&per_page=` |
| PUT | `/api/chapters/reorder` | 章节重排 |
| GET | `/api/chapters/{chapter_id}/outline` | 读章纲 |
| PUT | `/api/chapters/{chapter_id}/outline` | 存章纲 |
| POST | `/api/chapters/volumes/{volume_id}/chapters/{chapter_number}/generate-outline` | AI 生成章纲 |
| POST | `/api/chapters/volumes/{volume_id}/generate-outlines` | 按卷纲批量生成整卷章纲 |
| POST | `/api/chapters/{chapter_id}/generate-content` | AI 生成正文 |
| POST | `/api/chapters/{chapter_id}/generate-content/stream` | SSE 流式生成正文（仅本地模型） |
| POST | `/api/chapters/{chapter_id}/generate-summary` | AI 生成三种摘要 |
| POST | `/api/chapters/{chapter_id}/modify` | AI 按要求改写全章 |
| POST | `/api/chapters/{chapter_id}/ai-rewrite` | AI 改写选中段落 |
| GET | `/api/chapters/{chapter_id}/ai-suggestions` | AI 编辑建议，`?model=` |
| POST | `/api/chapters/{chapter_id}/apply-suggestions` | 采纳编辑建议 |
| POST | `/api/chapters/{chapter_id}/check-consistency` | AI 一致性检查 |
| POST | `/api/chapters/{chapter_id}/fix-consistency` | 单问题定向修复（优先片段修复） |
| POST | `/api/chapters/{chapter_id}/fix-all-consistency` | 多问题批量修复（最多 8 条） |
| GET | `/api/chapters/{chapter_id}/impact-analysis` | 修改/删除影响分析，`?type=modify\|delete` |
| GET | `/api/chapters/{chapter_id}/versions` | 版本历史 |
| POST | `/api/chapters/{chapter_id}/restore` | 回滚到指定版本 |
| GET | `/api/chapters/{chapter_id}/ai-flavor` | 规则化 AI 腔检测（评分、命中项，不调用模型） |
| POST | `/api/chapters/{chapter_id}/ai-flavor/fix` | 一键去 AI 味（段落级定点重写并保存，保留版本） |
| GET | `/api/chapters/novels/{novel_id}/toc` | 目录树 |
| GET | `/api/chapters/novels/{novel_id}/major-events` | 重大事件列表 |
| GET | `/api/chapters/novels/{novel_id}/search` | 全书搜索，`?keyword=&limit=` |
| GET | `/api/chapters/novels/{novel_id}/reading-progress` | 读取阅读进度 |
| PUT | `/api/chapters/novels/{novel_id}/reading-progress` | 保存阅读进度 |
| POST | `/api/chapters/system/backup` | 手动触发数据库备份 |

#### 章节详情响应（阅读器与编辑器共用）

```json
{
  "id": 12,
  "chapter_id": 12,
  "volume_id": 3,
  "volume_title": "第一卷 初入宗门",
  "chapter_number": 2,
  "title": "第二章 测灵大典",
  "outline": "章纲内容",
  "content": "正文……",
  "status": "completed",
  "detailed_summary": "详细摘要",
  "medium_summary": "中等摘要",
  "condensed_summary": "一句话摘要",
  "cliffhanger": "章末悬念",
  "word_count": 3200,
  "prev_chapter_id": 11,
  "next_chapter_id": 13,
  "prev_chapter_title": "第一章 入门",
  "next_chapter_title": "第三章 试炼"
}
```

- `prev/next` 跨卷自动衔接；无则返回 `null`。
- `status` 取值：`draft`（草稿）、`outline`（仅有章纲）、`completed`（正文已生成）。

#### 创建章节

请求 `{title?, outline?, content?}`，`chapter_number` 自动递增；响应 `{id, chapter_number}`。

生成章纲返回的是**章纲对象**（`chapter_number`、`title`、`core_event`、`characters_involved`、`key_dialogue_or_action`、`emotional_tone`、`cliffhanger`、`estimated_words`），**不含章节 ID**；需要 ID 时查卷内章节列表。

#### 分页阅读

`per_page` 为 0 或负数返回 `code=400`；`page` 越界会被夹到有效范围。

空正文响应仍包含全部字段，`content=""`、`total_paragraphs=0`、`total_pages=1`。

#### 正文生成（`POST /api/chapters/{chapter_id}/generate-content`）

- 目标全章约 **3000 字**（中文按字符计）：首段要求 1800–2400 字，不足 2800 字时自动续写，单次续写按剩余字数控制在 300–1200 字，模型调用最多 8 次。
- 若模型提前收尾导致片段过短（<300 字），会自动换「新场景」指令重试，仍失败才停止。
- 提示词内置「去 AI 味」约束：短句为主、段末不抒情总结、禁用「然而 / 值得注意的是 / 命运的齿轮 / 眼中闪过一丝 / 不禁」等套话。
- 生成后返回 `style_warnings`，命中项供前端提示「建议改写」，不影响正文落库。
- 推荐模型：`qwen3:4b` 正文质量与长度最好（思考模型，需 8192 预算）；`qwen2.5:7b` 速度更快、短输出更稳定。

响应：

```json
{
  "title": "第一章 测灵大典",
  "content": "正文……",
  "word_count": 3120,   
  "target_chars": 3000,
  "cliffhanger": "章末悬念",
  "segments": 3,
  "model_calls": 3,
  "style_warnings": [
    { "issue": "过渡词「然而」", "count": 3, "per_1000_chars": 0.96 }
  ]
}
```

字段说明：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `word_count` | number | 实际字符数，非英文单词数 |
| `target_chars` | number | 目标字数，固定 3000 |
| `segments` | number | 实际拼接的正文段数 |
| `model_calls` | number | 模型调用次数（含重试，≤ 8） |
| `style_warnings` | array | AI 腔命中项；为空数组表示未命中 |

#### 重排

```json
{ "volume_id": 3, "order": [13, 12, 11] }
```

`order` 必须**恰好包含该卷全部章节 ID**，重复或缺漏均返回 `code=400`。

#### 安全删除

- 默认会先做影响分析；存在关键未回收伏笔等风险时拒绝删除：

```json
{ "code": 400, "msg": "存在未回收关键伏笔……", "data": { "report": { ... } } }
```

- 用户确认后可加 `?force=true` 强制删除。
- 删除会先保存一条 `delete` 版本，本章埋设的伏笔标记为 `abandoned`，本章回收的伏笔退回 `pending`。

#### 版本与回滚

- 列表项：`id`、`version_number`、`operation`（`modify` / `delete` / `generate_content`）、`created_at`、`preview`。
- `restore` 请求 `{version_id}`，版本不属于该章节时返回 `code=400`。

#### 一致性检查与修复

`check-consistency` 请求 `{model, use_remote?}`，返回 `{has_issues, issues[], chapter_id, status}`。后端会清洗模型输出：

- 兼容模型直接返回数组（包装成 `has_issues` + `issues`）与字符串布尔值（`"true"`/`"false"`）。
- `severity` 非法值归一化为 `note`，`category` 非法值置空；`description` / `suggested_fix` 等字段按长度截断。
- 严格 schema 校验失败时会自动改用宽松模式再请求一次。

`fix-consistency` 请求 `{model, issue_description, suggested_fix?, original_text?, use_remote?}`：

- `original_text` 长度 ≥ 8 且能在正文中精确匹配时走「片段修复」：模型只改该片段，后端替换后返回 `{new_content, mode:"patch", replaced_text}`。
- 片段不可用时回退整章修复，返回 `{new_content, mode:"full"}`；结果过短或过长会被拒绝并返回 `code=400`。
- 整章修复若明显短于原文，本地模型会追加「输出完整正文」再试一次，远程不重试。

`fix-all-consistency` 请求 `{model, issues[], use_remote?}`，最多处理 8 条问题，返回 `{new_content, fixed_count}`。

#### 阅读进度

请求 `{chapter_id, paragraph_position}`，两者必须为整数，`paragraph_position >= 0`，且章节必须属于该小说，否则 `code=400`。

### 4.5 角色（11）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/characters/novels/{novel_id}/characters` | 角色列表 |
| GET | `/api/characters/characters/{character_id}` | 角色详情 |
| PUT | `/api/characters/characters/{character_id}` | 更新角色卡 |
| DELETE | `/api/characters/characters/{character_id}` | 删除角色 |
| GET | `/api/characters/novels/{novel_id}/items` | 物品/器灵列表 |
| POST | `/api/characters/novels/{novel_id}/items` | 新增物品/器灵 |
| PUT | `/api/characters/items/{item_id}` | 更新物品/器灵 |
| DELETE | `/api/characters/items/{item_id}` | 删除物品/器灵 |
| GET | `/api/characters/novels/{novel_id}/world-snapshot` | 世界状态快照，`?up_to_chapter=` |
| POST | `/api/characters/novels/{novel_id}/characters/extract` | 手动提取角色，`{chapter_id, model}` |
| POST | `/api/characters/novels/{novel_id}/characters/check-consistency` | 角色一致性检查，`{model}` |

角色字段：`id`、`novel_id`、`name`、`alias`、`gender`、`age`、`appearance`、`personality`、`background`、`abilities`、`current_status`、`importance`、`is_alive`、`notes`、`first_appearance_chapter`、`last_appearance_chapter`。

### 4.6 伏笔（4）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/foreshadows/novels/{novel_id}/foreshadows` | 分页列表，支持 `status`、`importance`、`min_chapter`、`max_chapter`、`page`、`per_page` |
| GET | `/api/foreshadows/novels/{novel_id}/foreshadows/stats` | 统计 |
| GET | `/api/foreshadows/novels/{novel_id}/foreshadows/reminders` | 待回收提醒，`?current_chapter=` |
| PUT | `/api/foreshadows/foreshadows/{foreshadow_id}` | 更新状态 |

列表响应为分页对象：

```json
{ "items": [], "total": 0, "page": 1, "per_page": 20, "pages": 0 }
```

统计字段：`total`、`by_status`、`by_importance`、`unfilled_rate`、`critical_unfilled`。

更新状态请求 `{status, resolved_chapter_number?, notes?}`，`status` **只接受 `filled` 或 `abandoned`**，否则 `code=400`。

伏笔字段：`id`、`chapter_id`、`buried_chapter_number`、`description`、`importance`（`critical`/`normal`/`minor`）、`status`（`pending`/`filled`/`abandoned`）、`expected_resolve_chapter`、`resolved_chapter_number`、`related_character_ids`（数组）、`notes`、`created_at`、`resolved_at`。

### 4.7 生成流水线（5）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/pipeline/pipelines/start-volume` | 启动整卷生成 |
| GET | `/api/pipeline/pipelines/{task_id}` | 轮询任务状态 |
| POST | `/api/pipeline/pipelines/{task_id}/pause` | 暂停 |
| POST | `/api/pipeline/pipelines/{task_id}/resume` | 继续 |
| POST | `/api/pipeline/pipelines/{task_id}/cancel` | 取消（当前步骤完成后停止，已生成内容保留） |

启动请求：

```json
{ "novel_id": 1, "volume_number": 1, "model": "qwen2.5:7b", "auto_continue": false }
```

- `novel_id`、`model` 必填且 `novel_id` 必须为整数；`volume_number` 默认 1，必须为正整数。
- `auto_continue=false`：每完成一个阶段会暂停，等待前端调用 `resume`。
- `auto_continue=true`：一口气跑到结束。
- 响应 `{task_id}`。

任务状态字段：`id`、`novel_id`、`volume_id`、`task_type`、`status`、`current_step`、`progress`、`model`、`created_at`、`updated_at`。

| 字段 | 取值 |
| --- | --- |
| `status` | `pending` / `running` / `paused` / `completed` / `failed` |
| `current_step` | `outline` / `chapter_outlines` / `content` / `summary` |
| `progress` | `0`–`100`；`failed` 时为 `-1` |

状态机约束：

- 只有 `pending` / `running` 可以 `pause`；
- 只有 `paused` 可以 `resume`；
- 其余组合返回 `code=400`，`msg` 形如「任务当前状态为 completed，无法暂停」。

### 4.8 远程 API 配置（7）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/remote_api_configs` | 配置列表 |
| GET | `/api/remote_api_configs/{config_id}` | 配置详情 |
| POST | `/api/remote_api_configs` | 新增配置 |
| PUT | `/api/remote_api_configs/{config_id}` | 更新配置 |
| DELETE | `/api/remote_api_configs/{config_id}` | 删除配置 |
| POST | `/api/remote_api_configs/{config_id}/activate` | 激活（互斥，仅一条有效） |
| POST | `/api/remote_api_configs/models` | 不传参返回已配置模型名；传 `{api_base, api_key}` 从远端拉取模型列表 |

配置字段：`id`、`name`、`api_base`、`api_key`、`has_api_key`、`model`、`provider`、`is_active`、`max_tokens`、`temperature`、`created_at`。

- 新增必填 `name`、`api_base`、`api_key`、`model`；`max_tokens` 必须为正整数。
- `api_key` 只以掩码返回（如 `sk-x****xxxx`），并附带 `has_api_key`；更新时回传空值或含 `*` 的占位符会保留原 Key。
- `temperature` 无论传什么值都固定为 `0`。
- 激活一个配置会自动停用其他配置。

### 4.9 Skill 管理（13）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/skills` | 版本列表 |
| GET | `/api/skills/{version_id}` | 版本详情 |
| POST | `/api/skills` | 新建版本 |
| PUT | `/api/skills/{version_id}` | 更新版本 |
| POST | `/api/skills/{version_id}/activate` | 激活版本 |
| DELETE | `/api/skills/{version_id}` | 删除非激活版本 |
| GET | `/api/skills/{version_id}/diff` | 与当前激活版本对比 |
| GET | `/api/skills/{version_id}/export` | 导出 |
| POST | `/api/skills/import` | 导入 |
| GET | `/api/skills/feedback` | 反馈数据分页列表 |
| GET | `/api/skills/feedback/stats` | 反馈统计 |
| PUT | `/api/skills/feedback/{log_id}` | 更新反馈记录 |
| GET | `/api/skills/labels` | 反馈标签 |

默认提示词模板在 `backend/services/skill_service.py`（`DEFAULT_SECTIONS_VERSION=3`），数据库只存运行时版本：空库首次启动自动生成默认版本，已有默认版本按版本号同步代码模板，前端无需关心初始化。

---

## 5. 数据模型与字段约束

| 模型 | 关键字段与约束 |
| --- | --- |
| Novel | `title` 必填、≤255；`outline`（映射列 `global_summary`）；`setting`；`created_at`、`updated_at` |
| Volume | `novel_id` 必填；`volume_number` 小说内唯一（后端自动生成）；`title` ≤255；`summary` |
| Chapter | `volume_id` 必填；`chapter_number` 卷内唯一；`title` ≤255；`outline`；`content`；`status` ≤20；`detailed_summary`、`medium_summary`；`condensed_summary` ≤500；`cliffhanger` ≤500；`is_important`、`manual_edit_flag` |
| Character | 见 4.5 字段表；`name` 用于角色识别 |
| Foreshadowing | 见 4.6；`chapter_id` 必填；`buried_chapter_number` 必填 |
| GenerationTask | 见 4.7；`progress` 为浮点 |
| ReadingProgress | 每本小说一条：`novel_id`、`chapter_id`、`paragraph_position` |
| VolumeSummary | 每卷一条：`summary`、`key_events`（JSON 字符串）、`character_arcs`（JSON 字符串） |
| ChapterVersion | `chapter_id`、`version_number`、`operation`、`content`、`detailed_summary`、`condensed_summary`、`cliffhanger` |

注意：

- `VolumeSummary.key_events` / `character_arcs` 在数据库中是 **JSON 字符串**，当前无对外读取接口。
- `Chapter.cliffhanger` 由正文生成自动写入，也可随章节详情读取。

---

## 6. 核心业务流程

### 6.1 单章创作主链路

```text
创建小说(POST /api/novels)
  → 生成总纲(POST /api/novels/{id}/generate-outline)
  → 生成卷纲(POST /api/volumes/novels/{id}/volumes/{n}/generate-outline)
  → 生成章纲(POST /api/chapters/volumes/{vid}/chapters/{n}/generate-outline)
  → 生成正文(POST /api/chapters/{cid}/generate-content)
  → 生成摘要(POST /api/chapters/{cid}/generate-summary)
  → 生成卷摘要(POST /api/volumes/{vid}/compress-summary)
```

前端交互要求：

1. 每个 AI 接口都可能耗时数十秒到数分钟，**必须显示加载态并允许取消 UI 操作**，不要按普通接口设置 5s 超时。
2. 生成成功后再刷新章节详情，不要本地伪造 `status`、`cliffhanger`。
3. 正文生成会覆盖已有正文，后端会先自动留存一条 `generate_content` 版本，前端需提供「版本历史 / 回滚」入口。
4. 摘要生成要求正文非空，否则返回 `code=400`「章节正文为空，请先生成正文」。
5. 正文生成长度固定按全章约 3000 字控制，前端不要按字数重复触发；若返回的 `style_warnings` 非空，展示「建议改写」入口即可，不要自动二次生成。
6. 采样参数由后端强制为确定性配置（`temperature=0`、固定 `seed`、结果缓存），相同输入重复请求返回同一份正文，详见第 10 节。

### 6.2 整卷流水线

1. `start-volume` 立即返回 `task_id`，后续通过轮询 `GET /pipelines/{task_id}` 展示进度（建议 1–2 秒一次）。
2. `status=completed` 时停止轮询并刷新目录；`failed` 时提示 `progress=-1` 并展示重试入口。
3. 整卷生成会按 `end_chapter - start_chapter + 1` 生成章纲数量，最多 200 章；章节编号在卷内从 1 开始。
4. 中途暂停后卷内已生成内容会保留；恢复后从当前阶段继续。

### 6.3 阅读器

- 目录：`GET /api/chapters/novels/{id}/toc`，返回卷 → 章两级树。
- 阅读：`GET /api/chapters/{chapter_id}` 或 `GET /api/chapters/{chapter_id}/paginated`。
- 翻页：使用返回的 `prev_chapter_id` / `next_chapter_id`，不要前端自行推算。
- 进度：滚动停止后节流保存 `PUT /api/chapters/novels/{id}/reading-progress`。
- 下载：`GET /api/novels/{id}/download`，按 `Blob` 处理，不要按 JSON 解析。

---

## 7. 前端示例代码

### 7.1 类型定义

```ts
export interface ApiEnvelope<T> {
  code: number;
  msg: string;
  data: T;
}

export interface Novel {
  id: number;
  title: string;
  outline: string;
  setting: string;
  created_at: string;
  updated_at: string;
}

export interface Volume {
  id: number;
  volume_number: number;
  title: string;
  summary: string;
  outline: string;
  chapter_count: number;
}

export type ChapterStatus = 'draft' | 'outline' | 'completed';

export interface ChapterDetail {
  id: number;
  chapter_id: number;
  volume_id: number;
  volume_title: string;
  chapter_number: number;
  title: string;
  outline: string;
  content: string;
  status: ChapterStatus;
  detailed_summary: string;
  medium_summary: string;
  condensed_summary: string;
  cliffhanger: string;
  word_count: number;
  prev_chapter_id: number | null;
  next_chapter_id: number | null;
  prev_chapter_title: string | null;
  next_chapter_title: string | null;
}

export type TaskStatus = 'pending' | 'running' | 'paused' | 'completed' | 'failed';
export type TaskStep = 'outline' | 'chapter_outlines' | 'content' | 'summary';

export interface GenerationTask {
  id: number;
  novel_id: number;
  volume_id: number | null;
  task_type: string;
  status: TaskStatus;
  current_step: TaskStep;
  progress: number;
  model: string;
  created_at: string;
  updated_at: string;
}
```

### 7.2 请求封装

```ts
const BASE_URL = 'http://127.0.0.1:5000';

export class BusinessError extends Error {
  constructor(public code: number, message: string, public data?: unknown) {
    super(message);
  }
}

export async function request<T>(
  path: string,
  init: RequestInit = {},
  timeoutMs = 600_000,
): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(`${BASE_URL}${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...(init.headers ?? {}) },
      signal: controller.signal,
    });

    const text = await res.text();
    let body: ApiEnvelope<T>;
    try {
      body = JSON.parse(text);
    } catch {
      throw new BusinessError(res.status, `响应不是 JSON（HTTP ${res.status}）`);
    }

    // 业务错误同样是 HTTP 200，必须看 code
    if (body.code !== 200) {
      throw new BusinessError(body.code, body.msg, body.data);
    }
    return body.data;
  } finally {
    clearTimeout(timer);
  }
}
```

### 7.3 典型调用

```ts
// 创建小说
const novel = await request<{ id: number; title: string }>('/api/novels', {
  method: 'POST',
  body: JSON.stringify({ title: '我的小说', setting: '修仙世界' }),
});

// 生成总纲（长耗时）
await request('/api/novels/' + novel.id + '/generate-outline', {
  method: 'POST',
  body: JSON.stringify({ model: 'qwen2.5:7b' }),
});

// 轮询流水线
async function pollTask(taskId: number, onUpdate: (t: GenerationTask) => void) {
  while (true) {
    const task = await request<GenerationTask>(`/api/pipeline/pipelines/${taskId}`);
    onUpdate(task);
    if (task.status === 'completed') return task;
    if (task.status === 'failed') throw new BusinessError(500, '生成失败，请重试');
    await new Promise((r) => setTimeout(r, 1500));
  }
}

// 下载 TXT（不能用 request 封装）
export async function downloadNovel(novelId: number) {
  const res = await fetch(`${BASE_URL}/api/novels/${novelId}/download`);
  if (!res.ok || !res.headers.get('content-type')?.includes('text/plain')) {
    throw new BusinessError(res.status, '下载失败');
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `novel_${novelId}.txt`;
  a.click();
  URL.revokeObjectURL(url);
}

// 保存阅读进度（节流调用）
await request('/api/chapters/novels/1/reading-progress', {
  method: 'PUT',
  body: JSON.stringify({ chapter_id: 12, paragraph_position: 30 }),
});
```

---

## 8. 异常与边界处理要求

| 场景 | 后端行为 | 前端要求 |
| --- | --- | --- |
| 请求体为空或非 JSON | 业务接口返回 `code=400`，不再返回 415 | 统一按 JSON 解析，提示 `msg` |
| `title` 为空 | `code=400`「标题不能为空」 | 表单层先做非空校验 |
| 资源不存在 | 一般返回 `code=400`；流水线详情返回 `code=404`（HTTP 仍为 200） | 展示空态或返回列表 |
| 缺少 `model` | `code=400`「必须指定模型名称」 | 生成前必须选择模型 |
| 模型不存在 | `code=500`，`msg` 含 Ollama 错误 | 提示切换模型 |
| AI 返回非法 JSON | 自动去 BOM/零宽字符/尾逗号、剥离代码块并按 Schema 归一化；仍失败时本地模型追加纠正提示重试，远程不重试 | 提供重试按钮，禁止重复点击并发请求 |
| 一致性修复只返回片段 | 片段修复失败自动回退整章；过短/过长结果直接拒绝并返回 `code=400` | 展示 `msg` 并允许重新修复 |
| 正文为空时生成摘要 | `code=400` | 生成摘要按钮需在正文存在后启用 |
| 分页 `per_page<=0` | `code=400` | 参数做正整数约束 |
| 重排缺漏/重复章节 | `code=400` | 提交前校验 `order` 覆盖全卷 |
| 关键伏笔未回收时删章 | 拒绝删除，`data.report` 说明风险 | 展示报告，二次确认后带 `force=true` |
| 流水线失败 | `status=failed`、`progress=-1` | 停止轮询，展示失败原因与重试 |
| 长耗时 AI 接口 | 同步阻塞返回 | 超时 ≥ 10 分钟，避免重复提交 |

并发与幂等要求：

- 同一章节的「生成正文」「生成摘要」「修改」互斥，前端需用按钮禁用 + 状态锁，避免并行覆盖。
- 创建小说、创建卷/章均为非幂等接口，重复提交会产生重复数据，需前端防抖。
- 流水线同一小说同一卷重复启动会产生并发写库，前端应保证卷内同时只有一个运行中任务。

---

## 9. 测试与验收

### 9.1 自动化测试

```bash
cd d:\project\novel_writer\backend
.\venv\Scripts\python.exe -m pytest tests -q
```

- `tests/test_api.py`：小说/卷/章 CRUD、阅读导航、分页、重排、进度、目录、下载、级联删除、错误信封。
- `tests/test_ai_flow.py`：总纲 → 卷纲 → 章纲 → 正文 → 摘要 → 卷摘要全链路，版本回滚、伏笔抽取、影响分析、流水线完成与状态机。
- `tests/test_determinism.py`：采样参数锁定、相同输入 5 次结果逐字节一致、相同请求只穿透模型一次。
- `tests/test_trend_service.py` / `tests/test_inspiration_service.py`：榜单抓取聚合、缓存与补更新、灵感卡片确定性。
- `tests/test_short_story.py`、`tests/test_skill_versions.py`、`tests/test_style_checker.py`、`tests/test_genre_entity.py`：短篇流程、Skill 版本同步、AI 腔检测与题材实体。
- 当前共 124 项通过。
- 测试使用临时 SQLite 与 AI 桩，不会写入正式 MySQL 数据。
- 真实环境工具：`scripts/seed_demo_data.py`（Mock 数据）、`scripts/warmup_model.py`（模型预热）、`scripts/verify_stability.py`（可复现性校验）。

### 9.2 真实环境联调

1. 确认 Ollama 在线：`GET http://127.0.0.1:11434/api/tags`。
2. 启动服务：`python run.py`。
3. 预热模型：`python scripts\warmup_model.py --model <模型名>`，确保首次生成与后续一致。
4. 按 6.1 链路逐个调用，核对 `code=200` 与数据库落库结果。
5. 易踩坑：`run.py` 为 debug 模式，**测试过程中修改后端 `.py` 会触发热重载并中断正在进行的 AI 请求**，联调期间不要改代码。

### 9.3 前端验收门禁

- [ ] 所有响应按 `body.code` 判定，不依赖 HTTP 200 判断成功。
- [ ] 下载接口按文件流处理。
- [ ] AI 接口有加载态、超时、重试与防重复提交。
- [ ] 流水线按 1–2 秒轮询，完成/失败后自动停止。
- [ ] 章节详情使用后端返回的 `prev/next`，不自行推算。
- [ ] 删除章节处理 `data.report` 与 `force=true` 二次确认。
- [ ] 阅读进度节流保存，切章时落库。

---

### 9.4 前端 Mock 数据脚本

```bash
cd d:\project\novel_writer\backend
.\venv\Scripts\python.exe scripts\seed_demo_data.py
```

脚本位于 [seed_demo_data.py](file:///d:/project/novel_writer/backend/scripts/seed_demo_data.py)，特点：

- 只清理 / 写入标题以「【演示】」开头的小说，**不会影响真实数据**；可反复执行，结果稳定。
- 不调用 AI，不依赖 Ollama，秒级完成。
- 执行后打印全部关键 ID（小说、卷、章节、角色、伏笔、任务），可直接复制到前端联调环境变量。

覆盖的演示数据：

| 小说 | 数据形态 | 用途 |
| --- | --- | --- |
| 【演示】星海归途 | 2 卷 4 章（3 章已完成、1 章仅章纲）、4 角色、3 关系、3 物品、3 事件、3 伏笔（pending/filled/abandoned 各一）、1 章节版本、3 生成任务（completed/paused/failed）、1 条阅读进度、卷摘要 | 目录、阅读器、编辑器、伏笔面板、版本回滚、任务状态展示 |
| 【演示】都市夜行者 | 1 卷 1 空章 | 列表、空态、未生成状态 |

注意：

- 演示小说的章节正文为静态文案；调用「生成正文」后会得到与该输入绑定的固定结果，重复调用不会变化。
- qwen3 系列属于思考模型：token 预算不足时输出会全是推理过程甚至空串。正文生成使用 8192、章末悬念使用 1024；若自定义调用，`num_predict` 建议不低于 4096。
- 若前端需要「失败任务」样式，直接使用脚本输出中 `generation_tasks` 里 `status=failed` 的任务 ID。

---

## 10. AI 输出稳定性（确定性约束）

### 10.1 统一强制规则

所有本地 Ollama 与远程 API 调用都经过同一条链路，采样参数由后端强制，前端无法改变：

| 参数 | 固定值 | 说明 |
| --- | --- | --- |
| `temperature` | `0` | 调用方传入任何值都会被忽略并记录 WARNING |
| `top_p` | `1` | 关闭核采样 |
| `top_k` | `1` | 每步只取概率最高的 token |
| `repeat_penalty` | `1.0` | 不做随机惩罚 |
| `presence_penalty` / `frequency_penalty` | `0` | 关闭 |
| `mirostat` | `0` | 关闭自适应采样 |
| `seed` | `sha256(模型 + 完整提示词)` 前 4 字节 | 相同输入恒定不变 |

- 仅 `num_predict`、`num_ctx`、`stop`、`keep_alive` 允许调用方覆盖，其余参数一律忽略。
- 相同「模型 + 提示词 + 参数」的输出按内容哈希缓存，重复请求直接返回同一份结果，不再访问模型。
- 远程 API（DeepSeek 等 OpenAI 兼容接口）同样固定 `temperature=0`；本地模型 JSON 格式失败会追加纠正提示重试，远程不重试以节省额度。
- 灵感卡片不经过模型，由规则 + `hashlib` 稳定索引生成，与 `temperature` 无关。

配置项：

| 配置键 | 默认值 | 说明 |
| --- | --- | --- |
| `AI_CACHE_ENABLED` | `1` | 设为 `0` 关闭缓存；关闭后仍依靠 `temperature=0` + 固定 seed 保持稳定 |
| `AI_CACHE_DIR` | `backend/ai_cache` | 结果缓存目录，删除目录即清空缓存 |

### 10.2 预热与可复现性校验

服务或模型刚启动时先预热一次，把权重加载进显存并建立 KV 缓存：

```bash
cd d:\project\novel_writer\backend
.\venv\Scripts\python.exe scripts\warmup_model.py --model qwen2.5:7b
```

- 默认调用 3 次：`run1` 为冷启动（加载模型），`run2` 之后应完全一致。
- `--keep-alive 30m` 控制模型驻留时长，默认 30 分钟；`-1` 表示常驻。
- 退出码非 0 表示预热后仍不一致，或模型无有效输出（思考模型需更大的 `num_predict`）。

思考模型（qwen3）自动切换预设，无需额外参数：

```bash
.\venv\Scripts\python.exe scripts\warmup_model.py --model qwen3:4b
```

| 项 | 普通模型 | qwen3（思考模型） |
| --- | --- | --- |
| 调用次数 | 3 | 2（单次约 2.5 分钟，只做加载） |
| `num_predict` | 1024 | 4096 |
| 驻留时长 | 30m | 2h |
| 超时 | 900s | 1800s |

需要验证思考模型预热后是否一致时，显式加 `--runs 3`。

再做可复现性校验：

```bash
.\venv\Scripts\python.exe scripts\verify_stability.py --model qwen2.5:7b --runs 5
```

脚本会先做一次预热（触发模型加载，不计入统计），再分别做两轮各 5 次相同请求，打印每次输出的 sha256 与偏差率：

1. 关闭缓存 → 验证模型级确定性
2. 打开缓存 → 验证接口级 100% 可复现

两次偏差率都必须为 `0.00%`，否则脚本以非 0 退出。

实测结果（每轮 5 次相同输入）：

| 模型 | 模型级（关闭缓存） | 接口级（开启缓存） |
| --- | --- | --- |
| `qwen2.5:7b` | 5/5 完全一致，偏差率 0% | 5/5 完全一致，偏差率 0% |
| `qwen3:4b` | 5/5 完全一致，偏差率 0% | 5/5 完全一致，偏差率 0% |

注意：模型冷启动后的**第一次**推理会因权重加载与 KV 缓存未建立而产生细微差异（实测首轮与后续轮次措辞不同）。脚本在统计前会用**相同提示词**预热一次，预热后两轮均为 0%。线上服务同样建议在启动后预热一次，或保持缓存开启——首次结果会被缓存固化，后续相同请求必然逐字节一致。

### 10.3 前端注意事项

- 相同请求重复提交会得到**完全相同**的正文，这是设计行为，不要用「再次生成」来获取不同版本。
- 需要不同内容时必须改变输入（章纲、上下文、模型），或由运维清空 `AI_CACHE_DIR` 后重试。
- 缓存命中时响应会明显变快，不代表没有真正生成，前端不要据此提示异常。

---

## 11. 已知限制

1. 无鉴权、无多用户隔离：所有数据对任何调用方可见，请勿直接暴露公网。
2. SSE 仅覆盖正文生成与通用生成（且仅本地模型）：流水线仍靠轮询，远程 API 走同步请求。
3. 远程 API 配置（`RemoteAPIConfig`）已提供完整 CRUD、激活与模型列表接口（见 4.8），Key 存本地数据库并以掩码返回；数据库与 `.env` 不要上传或提交。
4. 榜单抓取依赖晋江/番茄/豆瓣的公开页面结构，改版或断网时自动降级为旧缓存；番茄只取分类名作为题材信号。
5. 数据库迁移历史与初始建库脚本存在差异，现有 MySQL 库已通过增量迁移补齐；全新环境建议使用 `flask db upgrade` 并核对第 5 节字段。
6. 备份依赖本机 `mysqldump` 可执行文件，未安装时接口返回 `code=500`。
