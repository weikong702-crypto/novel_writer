# 安装文档

本文档说明如何从零搭建「小说工坊」的开发与运行环境。

## 一、环境要求

| 组件 | 版本要求 | 说明 |
|---|---|---|
| 操作系统 | Windows 10/11（脚本以 PowerShell / CMD 为主） | Linux/macOS 可手动执行等价命令 |
| Python | 3.10+（本项目在 3.12 验证） | 后端运行环境 |
| Node.js | 20.19+（本项目在 v26 验证） | Vite 8 要求 |
| MySQL | 8.x | 数据库，字符集 `utf8mb4` |
| Ollama | 最新版 | 本地大模型运行时，默认模型 `qwen2.5:7b` |

硬件建议：本地 7B 模型推理建议 16GB 以上内存；有独立显卡（8GB 显存以上）速度更佳。

## 二、依赖包清单

### 1. 后端 Python 包（`backend/requirements.txt`）

| 包 | 用途 |
|---|---|
| Flask | Web 框架与路由 |
| Flask-CORS | 允许前端 5173 跨域访问后端 5000 |
| Flask-SQLAlchemy | ORM 与数据库会话管理 |
| Flask-Migrate | Alembic 数据库迁移 |
| Flask-APScheduler | 定时任务（每月自动备份） |
| PyMySQL | MySQL 驱动 |
| cryptography | MySQL 8 默认认证方式所需 |
| requests | 调用 Ollama / 远程模型 HTTP 接口 |
| python-dotenv | 读取 `backend/.env` 配置 |
| pydantic | 生成结果的结构化校验 |
| loguru | 日志输出 |
| pytest | 回归测试 |

### 2. 前端 npm 包（`frontend/package.json`）

| 包 | 用途 |
|---|---|
| vue | 前端框架 |
| vue-router | 路由（Hash 模式） |
| pinia | 状态管理 |
| axios | HTTP 请求 |
| element-plus | UI 组件库 |
| @element-plus/icons-vue | 图标 |
| vite | 开发服务器与构建 |
| @vitejs/plugin-vue | Vue 单文件组件支持 |
| unplugin-vue-components | Element Plus 按需自动引入 |
| @vitejs/devtools* | Vite 开发调试工具（开发依赖） |

## 三、安装步骤

### 1. 创建数据库

使用 MySQL 客户端执行：

```sql
CREATE DATABASE novel_writer
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;
```

> 数据库名、账号、密码可自定义，但要与后面的 `.env` 保持一致。

### 2. 安装后端依赖

在项目根目录打开 PowerShell：

```powershell
cd backend
python -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

国内网络较慢时可加镜像：

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

### 3. 配置 `backend/.env`

先复制模板，再按自己的环境修改：

```powershell
cd backend
Copy-Item .env.example .env
notepad .env
```

`.env` 各项说明：

```ini
# Flask
FLASK_APP=run:app
FLASK_ENV=development
SECRET_KEY=请改成你自己的随机字符串

# MySQL 数据库
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root
DB_PASSWORD=你的数据库密码
DB_NAME=novel_writer

# Ollama 服务
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5:7b

# 可选：AI 结果缓存（默认开启）
AI_CACHE_ENABLED=1
# AI_CACHE_DIR=./ai_cache

# 可选：备份目录（默认 backend/backups）
# BACKUP_DIR=./backups
```

> `.env` 含数据库密码，已在 `.gitignore` 中排除，不要提交到 GitHub。

### 4. 初始化数据库表

**全新数据库**（推荐）：

```powershell
cd backend
.\venv\Scripts\python.exe -m flask db stamp head
```

> 应用启动时会用当前模型自动建表，`stamp head` 把迁移版本标记为最新，后续升级才能正常工作。

**已有数据库 / 拉取到新版本代码**：

```powershell
cd backend
.\venv\Scripts\python.exe -m flask db upgrade
```

### 5. 准备本地模型

安装 Ollama 后执行：

```powershell
ollama pull qwen2.5:7b
ollama list
```

如需换模型，修改 `.env` 的 `OLLAMA_MODEL`，或在页面「设置」中切换。

### 6. 安装前端依赖

```powershell
cd frontend
npm install
```

网络较慢可切换镜像：

```powershell
npm install --registry=https://registry.npmmirror.com
```

### 7. 配置模型与远程 API（首次启动后）

初始化顺序可以概括为：**建 MySQL 库 → 复制 `.env.example` 为 `.env` → 迁移/启动 → 打开设置页配置模型与远程 API**。

启动并打开 `http://127.0.0.1:5173` 后，点右上角「设置」：

1. **本地模型**：确认 Ollama 在线，选择默认模型（如 `qwen2.5:7b`）。
2. **远程 API 配置**（可选）：新增一条 OpenAI 兼容配置，填写名称、接口地址（如 `https://api.deepseek.com/v1`）、Key、模型名，可先「测试」或拉取模型列表，再点「激活」。Key 保存在本地数据库，界面与接口只显示掩码，例如 `sk-x****xxxx`。
3. 激活远程配置后，模型选择器的「远程 API 模型」分组即可选用。

> 不要把自己的 Key 写进代码或 `.env.example`。别人克隆项目后，只需在自己的设置页填写自己的 Key。

## 四、启动项目

### 方式一：一键启动（推荐）

双击根目录 `start.bat`。脚本会：

1. 检查 `backend/venv`、`frontend/node_modules` 是否存在；
2. 在独立窗口启动后端 `http://127.0.0.1:5000`；
3. 在独立窗口启动前端 `http://127.0.0.1:5173`；
4. 自动打开浏览器。

关闭对应命令行窗口即可停止服务。

### 方式二：手动启动

终端 1：

```powershell
cd backend
.\venv\Scripts\python.exe run.py
```

终端 2：

```powershell
cd frontend
npm run dev -- --host 127.0.0.1
```

访问 `http://127.0.0.1:5173`。

## 五、安装验证

```powershell
# 后端测试（在 backend 目录）
.\venv\Scripts\python.exe -m pytest -q

# 前端生产构建（在 frontend 目录）
npm run build

# 接口连通性
Invoke-RestMethod http://127.0.0.1:5000/api/novels
Invoke-RestMethod http://127.0.0.1:5000/api/novels/meta/genres
```

预期：测试全部通过（当前为后端 124 项），构建无报错，两个接口均返回 `code: 200`。

## 六、可选脚本

| 脚本 | 作用 |
|---|---|
| `backend/scripts/seed_demo_data.py` | 写入演示小说数据 |
| `backend/scripts/warmup_model.py` | 预热模型，减少首次生成等待 |
| `backend/scripts/verify_stability.py` | 校验 temperature=0 下的输出确定性（相同输入多次结果一致） |

示例：

```powershell
cd backend
.\venv\Scripts\python.exe scripts\seed_demo_data.py
.\venv\Scripts\python.exe scripts\warmup_model.py
.\venv\Scripts\python.exe scripts\verify_stability.py
```

## 七、Skill 与数据存放说明

本项目的数据库与缓存都不随仓库上传，别人克隆后也能得到一致的默认 Skill：

- **默认模板写在代码里**：全部默认提示词片段位于 `backend/services/skill_service.py`，`DEFAULT_SECTIONS_VERSION = 3`。
- **数据库只存运行时版本**：空库首次启动会自动执行 `init_default_skill()` 生成一条默认版本；已有默认版本会按版本号同步代码模板，用户自建版本不受影响。
- **因此不必上传数据库**：不提交数据库也能拿到同一套默认 Skill；在界面里另外保存的自定义 Skill 版本、小说数据、远程 API 配置都只存在本地库，不会随 Git 过去。
- **缓存与产物**：榜单缓存位于 `backend/data/trend_cache.json`，AI 结果缓存在 `backend/ai_cache/`，二者均由程序自动生成。

`.gitignore` 已忽略 `backend/data/`、`backend/ai_cache/`、`backend/backups/`、`*.sql`、`*.sql.gz`、`*.dump` 与 `.env`。请不要手动提交数据库导出文件，它们可能包含远程 API 的 Key。

## 八、常见问题

| 现象 | 原因与处理 |
|---|---|
| `Access denied for user 'root'` | `.env` 中数据库账号/密码错误，或 MySQL 未启动 |
| `Unknown database 'novel_writer'` | 未执行建库 SQL，先创建数据库 |
| 后端启动报 `BLOB, TEXT ... can't have a default value` | MySQL 版本限制，使用项目内迁移文件加列，不要手写 TEXT 默认值 |
| 页面能打开但接口报错 | 后端未启动或 5000 端口被占用，查看后端窗口日志 |
| `EADDRINUSE 5000 / 5173` | 端口被占用：`netstat -ano | findstr :5000`，结束对应 PID 后重启 |
| Ollama 报 `model not found` | 未 `ollama pull` 对应模型，或 `.env` 中模型名不一致 |
| 生成很慢或超时 | 本地 7B 模型首次加载较慢；可先运行 `warmup_model.py`，或改用更小模型/远程 API |
| 灵感页题材为空或提示榜单不可用 | 榜单需要访问晋江/番茄/豆瓣，网络不通时只展示旧缓存；确认能访问外网后点「刷新榜单」重试，缓存文件为 `backend/data/trend_cache.json` |
| 远程 API 报 401 / 额度不足 | 在「设置 → 远程 API 配置」检查 Key 与接口地址，重新测试或更换 Key；远程调用不重试以避免重复扣费 |
| PowerShell 提示禁止运行脚本 | 直接使用 `start.bat`，或执行 `powershell -ExecutionPolicy Bypass -File 脚本.ps1` |
| `npm install` 很慢 | 使用 npmmirror 镜像 |
| 前端请求 404 | 确认 Vite 代理 `/api` 指向 `http://127.0.0.1:5000` |
