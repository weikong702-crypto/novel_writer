# 小说工坊（NovelWriter）

一个本地运行的 AI 小说创作系统，覆盖长篇小说与独立短篇两种写作模式。

后端使用 Flask + SQLAlchemy + MySQL，前端使用 Vue 3 + Element Plus，模型可接入 Ollama 本地模型或任意 OpenAI 兼容远程 API。项目重点解决 AI 写作中常见的人物前后不一致、设定被遗忘、剧情套路化、提前收尾和不可复现等问题。

## 功能特性

### 长篇小说
- 完整创作链路：题材 → 人物 → 世界观 → 主线总纲 → 卷纲 → 章纲 → 正文
- 以「大事件」为单位分卷，支持批量生成卷草稿并人工确认
- 卷纲确认后可一次生成整卷章纲，再逐章生成正文
- 角色、器灵、物品、组织等多种角色卡，以及角色状态快照
- 伏笔的埋设、回收、放弃与按小说隔离的回滚
- 章节版本历史、覆盖前自动留档、一键恢复
- 整卷生成流水线，适合快速产出草稿

### 短篇模式
- 一部作品就是一篇独立短篇，不生成分卷和章节列表
- 目标篇幅 3000–20000 字，默认 6000 字，可按需调整
- 按「创意与设定 → 完整大纲 → 分段生成全文 → 整篇润色」完成
- 自动均衡分段，中间段不提前收尾，最后一段必须落实结局
- 整篇润色先生成候选稿，确认后才覆盖正文，旧稿自动存为版本

### 灵感
- 榜单题材趋势：聚合晋江文学城 5 个榜单（月度/季度/半年/总分/字数）、番茄小说 37 个男/女频分类、豆瓣读书图书榜，按「来源 + 书名 + 分类」去重
- 13 个题材（同人、无限流、恐怖、悬疑、言情、仙侠、玄幻、奇幻、武侠、科幻、历史、游戏、都市）显示热度占比、来源平台与代表作品（最多 10 条），仅有分类信号时标注「分类信号」
- 灵感卡片由规则确定性生成（与 `temperature` 无关，`hashlib` 稳定索引），每个题材 3 组创意母题，可「换一批」或「用这个开书」带入新建小说
- 榜单每日 04:00 自动更新；启动时若已过 04:00 且缓存早于当日 04:00 会立即补更新；缓存写入 `backend/data/trend_cache.json`（不入库、不进 Git）

### 写作质量
- 世界观、人物、总纲作为统一上下文注入所有生成环节
- 人物设定保存后自动同步角色库，避免继续使用旧数据
- 四层 AI 味控制：正例锚定、量化禁用词、段落级定点重写、结果复检
- 固定 `temperature=0`、固定采样参数与结果缓存，相同输入输出可复现
- SSE 中断时保留已生成内容并标记为草稿

### 工程能力
- Skill 提示词版本管理：新建、编辑、激活、回滚、版本对比、导入导出
- 生成、重写、回滚、删除等操作自动沉淀反馈数据
- 本地模型与远程 API 可随时切换；设置页可新增、编辑、激活、删除远程 API 配置并拉取模型列表，Key 在接口与界面均掩码显示
- 数据库定期备份，删除小说/卷/章前清理关联数据
- 用户可见错误统一友好化，不直接暴露数据库或接口堆栈

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python 3.12、Flask、SQLAlchemy、Flask-Migrate、Flask-APScheduler |
| 数据库 | MySQL 8（`utf8mb4`） |
| 模型 | Ollama 本地模型（默认 `qwen2.5:7b`）或 OpenAI 兼容远程 API |
| 前端 | Vue 3、Vite、Element Plus、Pinia、Vue Router、Axios |
| 测试 | pytest（后端接口与流程回归） |

## 快速开始

### 环境要求

- Windows 10/11
- Python 3.12
- Node.js 18 及以上
- MySQL 8
- Ollama（本地模型），或一个 OpenAI 兼容的远程 API

### 五步启动

```sql
-- 1. 创建数据库（在 MySQL 中执行）
CREATE DATABASE novel_writer CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

```powershell
# 2. 安装后端依赖（在 backend 目录）
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. 复制配置模板并修改数据库密码（在 backend 目录）
Copy-Item .env.example .env
notepad .env

# 4. 准备本地模型（安装 Ollama 后执行）
ollama pull qwen2.5:7b

# 5. 安装前端依赖（在 frontend 目录）
npm install
```

回到项目根目录双击 `start.bat`，浏览器会自动打开 `http://127.0.0.1:5173`。

> 首次运行请务必用 `.env.example` 生成自己的 `.env`，真实数据库密码不要提交到 Git。
> 更完整的安装、数据库初始化和排错说明见 [INSTALL.md](./INSTALL.md)。

### 选择模型

- 本地模型：启动 Ollama 后，在「设置 → 本地模型」中选择并设为默认。
- 远程 API：在「设置 → 远程 API 配置」填写名称、接口地址、Key、模型名并激活；支持从服务端拉取模型列表，激活后可在模型选择器的「远程 API 模型」分组中选用。

> 数据库除小说数据外还保存远程 API 配置（含 Key），属于本地运行数据，不要上传或提交；Key 不要写进代码或 `.env` 示例，别人克隆项目后在自己的设置页填写自己的 Key 即可。

## 项目结构

```text
novel_writer/
├─ start.bat                  # 一键启动前后端
├─ .gitignore                 # Git 忽略规则
├─ README.md                  # 项目说明
├─ INSTALL.md                 # 安装与依赖说明
├─ USAGE.md                   # 功能使用说明
├─ backend/
│  ├─ run.py                  # 后端入口（默认 5000 端口）
│  ├─ config.py               # 应用配置、数据库与模型参数
│  ├─ .env.example            # 后端配置模板（复制为 .env 使用）
│  ├─ requirements.txt        # Python 依赖
│  ├─ agents/                 # 总纲、卷纲、章纲、正文、摘要等生成代理
│  ├─ routes/                 # 各业务 REST 接口
│  ├─ services/               # 题材、人物、角色追踪、Skill、流水线等服务
│  ├─ models/                 # ORM 模型
│  ├─ migrations/             # Alembic 数据库迁移
│  ├─ scripts/                # 演示数据、模型预热、稳定性校验脚本
│  ├─ data/                   # 榜单缓存等运行产物（运行时生成，不进 Git）
│  └─ tests/                  # pytest 回归测试
└─ frontend/
   ├─ vite.config.js          # 开发端口 5173，/api 代理到 5000
   ├─ package.json            # 前端依赖
   └─ src/
      ├─ views/               # 页面
      ├─ components/          # 公共组件
      ├─ api/                 # 接口封装
      └─ router/              # 路由
```

## 推荐使用流程

### 长篇

```text
新建小说（标题 + 题材）
  → 补全主角与重要人物
  → 填写世界观并保存
  → 生成或编写主线总纲
  → 批量生成多卷草稿并确认卷纲
  → 生成整卷章纲
  → 逐章生成正文
  → 阅读 / 编辑打磨，角色与伏笔自动沉淀
```

### 短篇

```text
新建小说（标题 + 题材 + 独立短篇 + 目标字数）
  → 填写创意、人物、世界观
  → 生成或编写完整短篇大纲并保存
  → 进入正文，AI 生成全文
  → AI 整篇润色，确认候选稿后保存
  → 阅读或下载 TXT
```

## 常用命令

```powershell
# 后端（在 backend 目录）
.\venv\Scripts\python.exe run.py
.\venv\Scripts\python.exe -m pytest -q
.\venv\Scripts\python.exe -m flask db upgrade

# 前端（在 frontend 目录）
npm run dev -- --host 127.0.0.1
npm run build
```

## 默认地址

- 前端：http://127.0.0.1:5173
- 后端：http://127.0.0.1:5000
- 健康检查：http://127.0.0.1:5000/api/novels
- Ollama：http://127.0.0.1:11434

## 文档

- [INSTALL.md](./INSTALL.md)：环境要求、依赖包清单、安装步骤、启动与排错
- [USAGE.md](./USAGE.md)：各页面功能、长篇与短篇完整写作流程

## 说明

- 本项目为本地优先工具，默认只监听 `127.0.0.1`，不包含用户登录与公网部署能力。
- 灵感页的榜单与创意卡片不写入数据库；榜单缓存位于 `backend/data/trend_cache.json`，已被 `.gitignore` 忽略。
- 生成内容的版权与合规责任由使用者自行承担，请遵守所使用模型的许可与当地法律法规。
