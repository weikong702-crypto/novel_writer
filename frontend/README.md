# 小说工坊 · 前端

小说工坊（NovelWriter）的前端工程，负责小说库、灵感、章节编辑、Skill 管理等页面。

## 技术栈

| 技术 | 用途 |
|---|---|
| Vue 3（`<script setup>`） | 页面与组件 |
| Vite | 开发服务器与生产构建 |
| Element Plus | UI 组件库（按需自动引入） |
| Vue Router（Hash 模式） | 页面路由 |
| Pinia | 状态管理 |
| Axios | 接口请求 |

## 启动与构建

先确保后端已在 `http://127.0.0.1:5000` 启动。

```bash
# 安装依赖
npm install

# 开发模式（端口 5173，/api 代理到 5000）
npm run dev

# 生产构建，产物在 dist/
npm run build
```

开发端口为 **5173**，`/api` 请求会由 Vite 代理到 `http://127.0.0.1:5000`，因此前端代码里直接写 `/api/...` 相对路径即可。也可以直接双击项目根目录的 `start.bat` 一键启动前后端。

## 页面路由

| 路由 | 页面 | 说明 |
|---|---|---|
| `/#/novels` | 小说库 | 新建、搜索、打开小说 |
| `/#/inspiration` | 灵感 | 榜单热门题材与创意方向，可带入新建小说 |
| `/#/novels/:novelId` | 小说详情 | 题材、人物、世界观、总纲 |
| `/#/novels/:novelId/volumes` | 目录/卷章 | 卷、章、卷纲与章纲 |
| `/#/novels/:novelId/chapters/:chapterId` | 章节阅读 | 阅读模式 |
| `/#/novels/:novelId/chapters/:chapterId/edit` | 章节编辑 | 正文编辑与 AI 生成/修改 |
| `/#/novels/:novelId/characters` | 角色管理 | 角色卡、物品/器灵、状态快照 |
| `/#/novels/:novelId/foreshadows` | 伏笔管理 | 伏笔查询、回收、放弃 |
| `/#/novels/:novelId/pipeline` | 整卷生成 | 整卷生成流水线 |
| `/#/skills` | Skill 管理 | 提示词版本与反馈数据 |
| `/#/settings` | 设置 | 本地模型、远程 API 配置、备份 |

## 目录结构

```text
src/
├─ api/            # 接口封装（统一读取 body.code）
├─ components/     # 公共组件（模型选择器等）
├─ router/         # 路由表
├─ views/          # 页面
├─ App.vue         # 顶部导航：小说库 / 灵感 / Skill 管理
└─ main.js         # 入口
```

## 约定

- 后端业务失败仍返回 HTTP 200，必须按响应体 `code` 判断成功与否。
- 长耗时 AI 接口需要加载态与防重复提交，超时时间要显著大于普通接口。
- TXT 下载接口返回文件流，按 `Blob` 处理，不要按 JSON 解析。
- 灵感页的「用这个开书」通过 `sessionStorage` 把创意带入小说库的新建弹窗。
