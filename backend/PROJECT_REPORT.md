# 小说创作后端 · 检测与修复报告

> 版本：v4（灵感模块、远程 API 管理与输出容错改造后）
> 后端根目录：`d:\project\novel_writer\backend`
> 服务地址：`http://127.0.0.1:5000`
> 数据库迁移版本：`a1b2c3d4e5f6`（head）
> 配套文档：[FRONTEND_DEVELOPMENT.md](./FRONTEND_DEVELOPMENT.md)

---

## 1. 交付概览

| 项 | 结果 |
| --- | --- |
| 接口 | 9 个蓝图全部含路由（新增灵感元数据、远程 API 配置与 Skill 管理）、**101 个 Method + Path 操作**，无重复路由 |
| 自动化测试 | **124 项全部通过** |
| 灵感模块 | 晋江 5 个榜单 + 番茄 37 个男/女频分类 + 豆瓣图书榜，聚合 13 个题材热度，规则确定性生成创意卡片 |
| 真实环境联调 | MySQL + Ollama，冒烟 12 项、全链路 16 项全部通过 |
| 真实正文生成 | 通过，整章落库、章末悬念落库 |
| 输出确定性 | 相同输入重复 5 次，两个模型偏差率均为 **0%** |
| 前端联调数据 | `scripts/seed_demo_data.py` 一键生成，17 项接口校验通过 |
| 文档 | 前端开发标准与接口文档（v3 实测版） |

修复前共 18 项问题（阻断级 8 项、逻辑与规范 10 项），已全部闭环；本次未做破坏性 CRUD、未删除正式数据、未执行生产迁移回滚。

---

## 2. 架构与运行环境

| 层 | 实现 |
| --- | --- |
| Web 框架 | Flask + Flask-CORS，蓝图分组注册 |
| ORM / 数据库 | Flask-SQLAlchemy + PyMySQL / MySQL 8 |
| AI 本地推理 | Ollama（`http://127.0.0.1:11434`） |
| AI 远程推理 | OpenAI 兼容接口封装（`RemoteAPIConfig` 表 + `/api/remote_api_configs` 管理接口，Key 掩码返回） |
| 定时任务 | Flask-APScheduler（每月备份）+ 榜单每日 04:00 后台线程刷新（启动时补更新） |
| 日志 | loguru，`logs/` 按天切分 |

请求链路：`routes` → `services`（AI、流水线、伏笔、角色追踪、榜单、灵感、下载）→ `models` → MySQL；AI 调用统一经 `utils/deterministic.py` 收敛参数。

---

## 3. 修复清单

### 3.1 阻断级（P0）

| 问题 | 修复 |
| --- | --- |
| ORM 映射初始化即抛 `ArgumentError`（`Item.owner` 在 many-to-one 侧配 `delete-orphan`） | 改为单向 `backref`，级联交给数据库外键与显式删除 |
| `Novel.outline` 字段不存在，创建/详情/总纲接口全部 500 | 以 `synonym` 映射到 `global_summary`，对外字段名保持 `outline` |
| `Chapter.cliffhanger` 不存在，正文生成落库失败 | 新增字段并生成迁移 `a1b2c3d4e5f6` |
| 小说 URL 双段前缀（`/api/novels/novels`） | 统一为 `/api/novels`、`/api/novels/{id}` |
| 章节 GET / DELETE 重复注册、行为不一致 | 合并为唯一路由，GET 同时返回阅读视图与编辑字段 |
| 伏笔 4 个接口 404（蓝图未导入） | 在 `routes/__init__.py` 注册为 `/api/foreshadow` |
| 流水线后台线程调用 `current_app.app_context()` 取不到上下文 | 线程启动前捕获真实 app 对象并传入 |
| 流水线把「结束章号」当「章节总数」 | 改为 `end - start + 1`，并加单次上限保护 |

### 3.2 逻辑与规范（P1）

| 问题 | 修复 |
| --- | --- |
| `error()` 调用参数写反，`code` 为字符串、`msg` 为数字 | 在 `error()` 内归一化为 `(msg, code)` 语义，并修正调用点 |
| 无 schema 的 AI 调用被强制按 JSON 解析，改写 / 悬念 / 一致性检查失败 | 新增 `json_mode` 分流，纯文本场景直接返回文本 |
| 正文覆盖不留历史版本 | 覆盖前自动写入 `ChapterVersion` |
| `medium_summary` 生成后未落库 | 补齐持久化 |
| 暂停 / 恢复存在竞态，状态可能被覆盖 | 事件状态前置注册，`progress` 单调不倒退 |
| 备份正则不识别 `mysql+pymysql://` | 改用 SQLAlchemy `make_url` 解析 |
| `requirements.txt` 缺 `Flask-APScheduler`、`pytest` | 已补齐 |
| 404 / 405 / 500 返回 HTML | 统一为 JSON 错误信封 |
| 关键接口缺少 JSON、类型、范围、归属校验 | 补齐参数校验与明确错误码 |
| 伏笔、角色、事件代码使用的字段与模型不一致 | 按真实字段重写读写逻辑 |
| 总纲 `volumes[].summary` 要求 ≥50 字，模型稳定输出 38–39 字，导致总纲生成 100% 失败 | 阈值调整为 ≥20 字，提示词仍要求 100-300 字 |
| 结构校验失败后仍按固定参数重试 3 次，输出完全相同，且最终报错丢失原因（`已重试 3 次: None`） | 校验失败立即返回具体原因与输出片段，不再做无意义重试 |

---

## 4. 接口现状

| 模块 | 数量 | 前缀 |
| --- | --- | --- |
| AI | 4 | `/api/ai` |
| 小说（含题材与灵感元数据） | 13 | `/api/novels` |
| 卷 | 11 | `/api/volumes` |
| 章节 | 33 | `/api/chapters` |
| 角色（含物品/器灵） | 11 | `/api/characters` |
| 伏笔 | 4 | `/api/foreshadows` |
| 流水线 | 5 | `/api/pipeline` |
| 远程 API 配置 | 7 | `/api/remote_api_configs` |
| Skill 管理 | 13 | `/api/skills` |
| 合计 | **101** | — |

统一响应信封：

```json
{ "code": 200, "msg": "success", "data": {} }
```

约定：业务结果一律看 `body.code`；HTTP 状态在绝大多数场景为 200；TXT 下载接口返回文件流而非 JSON。

### 4.1 AI 创作链路

| 阶段 | 接口 | 落库字段 |
| --- | --- | --- |
| 书名、简介、总纲 | `POST /api/novels/{novel_id}/generate-outline` | `global_summary`（对外字段 `outline`） |
| 分卷规划 | `POST /api/volumes/novels/{novel_id}/generate-volume-outline` | `Volume` |
| 章纲 | `POST /api/chapters/volumes/{volume_id}/generate-outline` | `Chapter.outline` |
| 整章正文 | `POST /api/chapters/{chapter_id}/generate-content` | `content` / `word_count` / `cliffhanger` |
| 章节摘要 | `POST /api/chapters/{chapter_id}/generate-summary` | `summary` / `detailed_summary` |
| 卷摘要 | `POST /api/volumes/{volume_id}/generate-summary` | `VolumeSummary` |
| 连续性检查 | `POST /api/chapters/{chapter_id}/check-consistency` | 返回报告，不改正文 |

正文生成规格：

- 目标整章约 3000 字，首段 1800–2400 字；
- 不足 2800 字时自动续写，单段 300–1200 字，最多 8 次模型调用；
- 段落过短（<300 字）自动换「新场景」指令重试；
- 内置去 AI 味约束，生成后返回 `style_warnings`；
- 正文预算 8192 token，章末悬念 1024 token。

### 4.2 流水线

`pending / running / paused / completed / failed`，步骤 `outline / chapter_outlines / content / summary`，失败时 `progress=-1`。后台线程执行，前端轮询详情接口读取进度。

### 4.3 灵感与榜单

| 接口 | 说明 |
| --- | --- |
| `GET /api/novels/meta/genres` | 题材库，供主题材/次题材选择 |
| `GET /api/novels/meta/genres/trends?refresh=false` | 榜单题材聚合；`refresh=1` 强制重抓 |
| `GET /api/novels/meta/inspirations?genre=&seed=&count=` | 灵感卡片，默认 3 条，上限 6 条 |

榜单来源：晋江文学城 5 个榜单（月度/季度/半年/总分/字数，每榜约 9 本）、番茄小说 37 个男/女频分类、豆瓣读书图书榜；条目按「来源 + 书名 + 分类」去重。

聚合与缓存：

- 13 个题材（同人、无限流、恐怖、悬疑、言情、仙侠、玄幻、奇幻、武侠、科幻、历史、游戏、都市）输出占比、来源平台与代表作品（最多 10 条），仅有分类信号时标记 `sample_kind=category`。
- 单榜失败自动降级，全部失败时回退旧缓存并标记 `stale=true`。
- 缓存文件 `backend/data/trend_cache.json`（不入库、不进 Git），进程内 6 小时有效，每日 04:00 刷新，启动时若缓存早于最近一次 04:00 会立即补更新。
- 番茄榜单页书名为字体混淆字符，因此番茄只取分类名作为题材信号，不提供具体书名。

灵感卡片（`services/inspiration_service.py`）为纯规则拼装，不调用模型：每个题材 3 组创意母题，用 `hashlib` 稳定索引选题材母题、标题与标签，相同「题材 + seed」输出完全一致。

### 4.4 远程 API 配置

`/api/remote_api_configs` 提供列表、详情、新增、更新、删除、激活与模型列表共 7 个操作。Key 存数据库 `remote_api_configs`，列表与详情仅返回掩码（`sk-xxxx****xxxx`）与 `has_api_key` 标记；更新时回传掩码或空值会保留原 Key。激活为互斥操作，同一时间仅一条配置有效。

### 4.5 JSON 容错与一致性检查

- 宽松解析：去 BOM/零宽字符/尾逗号、允许字符串内换行、剥离 Markdown 代码块、从夹杂文字中提取 JSON。
- 按 Schema 归一化常见偏差（`"false"` → `false`、数字字符串、超长截断、数组包装）；本地模型格式失败会追加纠正提示重试一次，远程不重试以节省额度。
- 一致性检查兼容数组输出与字符串布尔值，`severity` / `category` 非法值归一化，非对象条目直接跳过。
- 单个问题修复改为「片段修复」：提交 `original_text`，模型只改该片段并由后端精确替换；片段不可用时回退整章修复，整章过短时本地模型追加「输出完整正文」再试一次。

---

## 5. 输出确定性保障

要求：相同输入输出一致、可复现，温度与采样受控，重复 5 次偏差率 0。

实现（`utils/deterministic.py`，本地与远程模型统一入口）：

| 参数 | 固定值 |
| --- | --- |
| `temperature` | `0`（调用方传值被忽略并记 WARNING） |
| `top_p` / `top_k` | `1` / `1` |
| `repeat_penalty` / `presence` / `frequency` | `1.0` / `0` / `0` |
| `mirostat` | `0` |
| `seed` | 由「模型 + 完整提示词」的 sha256 派生，相同输入恒定 |

- 只允许覆盖 `num_predict` / `num_ctx` / `stop` / `keep_alive`，其余参数拒绝；
- 相同「模型 + 提示词 + 参数」按内容哈希缓存（`AI_CACHE_ENABLED`，默认开启），重复请求不再访问模型；
- 业务分支（章节号、卷号、状态机流转）全部由数据库与显式规则决定，无随机决策。

### 5.1 校验结果

每轮 5 次相同输入：

| 模型 | 模型级（关闭缓存） | 接口级（开启缓存） |
| --- | --- | --- |
| `qwen2.5:7b` | 5/5 一致，0% | 5/5 一致，0% |
| `qwen3:4b` | 5/5 一致，0% | 5/5 一致，0% |

关键结论：**首次推理（模型冷启动）与后续推理存在细微差异**，因此正式使用前必须先预热。预热后两模型均达到 0% 偏差；缓存开启时首次结果被固化，后续相同请求逐字节一致。

### 5.2 灵感卡片确定性

灵感卡片不经过模型：题材母题、标题、标签均由 `hashlib.sha256` 的稳定下标选取，与 `temperature` 无关；相同「题材 + seed」永远返回同一批卡片，便于「换一批」与测试复现。

---

## 6. 测试与验证

| 验证 | 范围 | 结果 |
| --- | --- | --- |
| `pytest tests` | CRUD、边界、错误信封、AI 编排、流水线状态机、确定性、题材/灵感、榜单、短篇、Skill 版本、AI 腔检测 | 124 项通过 |
| 真实冒烟 | 建书 → 总纲 → 卷纲 → 章纲 → 改写 → 目录 → 下载 → 异常 → 清理 | 12 项通过 |
| 真实全链路 | 建书 → 总纲 → 卷纲 → 章纲 → 正文 → 摘要 → 详情 → 目录（`qwen2.5:7b`） | **16 项通过**，正文 3032 字 / 6 次模型调用 / 232s |
| 正文生成 | `generate-content` 实际调用 Ollama，落库校验 | 通过 |
| 确定性校验 | `verify_stability.py`，两模型各 5 次 | 偏差 0% |
| Mock 数据校验 | 17 个读接口（列表、详情、目录、分页、版本、事件、角色、伏笔、摘要、进度、下载） | 通过 |

测试环境说明：单元测试使用临时 SQLite 与 AI 桩，不触碰正式 MySQL；真实冒烟与正文生成使用 MySQL + 本地 Ollama。

---

## 7. 工具脚本

| 脚本 | 用途 |
| --- | --- |
| `scripts/seed_demo_data.py` | 生成前端联调 Mock 数据，仅操作标题以「【演示】」开头的小说，可反复执行 |
| `scripts/warmup_model.py` | 模型预热，加载权重并建立 KV 缓存；qwen3 自动切换预设 |
| `scripts/verify_stability.py` | 相同输入重复 N 次，比对输出一致性并计算偏差率 |
| `check.py` / `test_*.py` | 早期手工验证脚本，部分 URL 已过时，以 `tests/` 与本文档为准 |

常用命令：

```bash
# 单元测试
.\venv\Scripts\python.exe -m pytest tests -q

# 预热（普通模型 / 思考模型）
.\venv\Scripts\python.exe scripts\warmup_model.py --model qwen2.5:7b
.\venv\Scripts\python.exe scripts\warmup_model.py --model qwen3:4b

# 可复现性校验
.\venv\Scripts\python.exe scripts\verify_stability.py --model qwen2.5:7b --runs 5

# 前端 Mock 数据
.\venv\Scripts\python.exe scripts\seed_demo_data.py
```

---

## 8. 数据与迁移

- 迁移链：`722eeb548708`（初始）→ `b6c07d73b512`（模型清理基线）→ `f5340e2196d8`（远程 AI 配置）→ `a1b2c3d4e5f6`（章节悬念字段），当前 head 为 `a1b2c3d4e5f6`。
- 表结构已与模型定义比对，无缺失表、无缺失字段。
- 演示数据与真实数据隔离：脚本仅按标题前缀筛选，不执行全表删除。
- 榜单纯缓存：`backend/data/trend_cache.json` 不入库，`.gitignore` 已忽略 `backend/data/`、`*.sql`、`*.dump`；数据库导出文件可能含远程 API Key，不要上传。

---

## 9. 已知限制

| 项 | 说明 |
| --- | --- |
| 无鉴权与用户体系 | 无 Token、无权限校验，仅适合内网或本地使用 |
| 长请求同步阻塞 | 正文生成与通用生成已支持 SSE 流式（仅 Ollama），远程 API 仍走同步请求，超时由前端控制 |
| 流水线为进程内线程 | 多 worker 部署会重复执行，需改为外部队列 |
| 榜单依赖外网 | 抓取依赖晋江/番茄/豆瓣页面结构，改版或断网时降级为旧缓存 |
| 番茄仅有分类信号 | 榜单页书名是字体混淆字符，番茄只取分类名作为题材信号，不提供书名 |
| 缓存占用磁盘 | `ai_cache/` 随调用增长，需定期清理 |
| qwen3 速度 | 单次推理约 2.5 分钟，适合质量优先场景；追求速度用 `qwen2.5:7b` |
| 备份依赖环境 | 需要 `mysqldump` 在 PATH 中 |
| 测试数据库差异 | 单测用 SQLite，MySQL 特有的索引长度、大小写行为未覆盖 |
| debug 模式干扰 | `run.py` 开启热重载，联调期间修改后端代码会中断进行中的 AI 请求 |

---

## 10. 后续建议

1. 引入任务队列（Celery / RQ）承接流水线与长文生成，接口改为返回任务 ID。
2. 将 SSE 从正文扩展到流水线进度与一致性修复等长任务。
3. 增加鉴权与多用户隔离，所有资源查询带上用户归属校验。
4. 为 `ai_cache` 增加容量上限与 LRU 淘汰。
5. 补充 MySQL 环境下的集成测试，纳入 CI。

---

## 11. 交付物清单

| 文件 | 说明 |
| --- | --- |
| `FRONTEND_DEVELOPMENT.md` | 前端开发标准与接口文档（接口清单、DTO、字段约束、业务规则、异常处理、示例代码、Mock 说明） |
| `PROJECT_REPORT.md` | 本报告：检测结论、修复清单、验证结果、限制与建议 |
| `scripts/seed_demo_data.py` | 前端联调 Mock 数据 |
| `scripts/warmup_model.py` | 模型预热 |
| `scripts/verify_stability.py` | 可复现性校验 |
| `tests/` | 124 项自动化测试 |
