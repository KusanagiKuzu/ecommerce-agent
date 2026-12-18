# 电商运营 Agent · 本地启动与团队协作说明

在包含 app、frontend 和 requirements.txt 的仓库根目录打开 PowerShell。首次安装见[项目说明](README.md)。

## 一、日常开发启动（推荐：双端口热更新模式）

前后端都在频繁改动或经常切换 Git 分支时，**请统一使用本模式**。前端直接读取 `frontend/src/` 源码并热更新，彻底避免“切分支后界面还是旧的”的问题。

需要打开 **2 个终端**：

### 终端 1：启动后端 FastAPI（端口 `8000`）

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 终端 2：启动前端 Vite 开发服务器（端口 `5173`）

```powershell
npm.cmd --prefix frontend run dev
```

### 访问地址与端口差异（关键）

- 浏览器打开：**`http://localhost:5173`**
- `frontend/vite.config.ts` 已配置反向代理，会自动将 `/api`、`/chat`、`/operations`、`/jobs`、`/reports` 等接口请求转发至 `http://127.0.0.1:8000`。
- **切分支与端口对应关系（务必注意，避免前后端错配）**：
  - **`http://localhost:5173`（推荐）**：实时读取**当前所在 Git 分支**的 `frontend/src/` 源码。切到哪个分支，刷一下就看到哪个分支的最新界面，不需要重新 `build`。
  - **`http://127.0.0.1:8000`**：只加载上一次 `npm.cmd --prefix frontend run build` 留在 `app/static/dist/` 里的静态包。**每次切换 Git 分支或拉取前端更新后，若不重新执行 `npm.cmd --prefix frontend run build`，`8000` 端口会一直残留上一个分支的旧前端页面**，导致前后端版本不匹配。
- 首次启动前配置独立的管理员密码。

---

## 二、单端口打包模式（验收 / 部署用）

如果需要验证生产打包效果、或只开一个端口运行：

```powershell

# 1. 重新编译前端（输出到 app/static/dist/，该目录已被 .gitignore 忽略）
npm.cmd --prefix frontend run build

# 2. 启动后端（由 FastAPI 直接托管 app/static/dist/）
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- 浏览器打开：**`http://127.0.0.1:8000`**（刚重新打包建议按 `Ctrl + F5` 强制刷新）。

---

## 三、首次安装环境

准备 **Python 3.12** 与 **Node.js 20+**（推荐同时安装 `uv` 或 `pnpm`）。新克隆的仓库不包含 `.venv`、`node_modules` 和 `app/static/dist/`。

```powershell

# 1. 创建 Python 虚拟环境并安装后端依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 初始化本地配置文件
if (!(Test-Path .env)) { Copy-Item .env.example .env }

# 3. 安装前端依赖
npm.cmd --prefix frontend install
```

### `.env` 常用配置说明

- `DEEPSEEK_API_KEY`：启用 AI 对话、经营诊断、竞品与研究报告时必填（真实模型与部分 MCP 查询可能计费）。
- `DATABASE_URL`：留空默认使用本地 SQLite（自动初始化 `electric_agent.db`）；如需 PostgreSQL 见下方说明。
- `SCHEDULER_ENABLED`：纯本地开发/调试不想触发定时任务时，可设为 `0`。
- `MCP_TRUST_ENV`：默认 `false`（忽略系统代理）；如果本机需要通过系统代理访问海外 MCP（如 Apify），可设为 `true`。
- 严禁将 `.env`、密钥、数据库文件提交到 Git。

### 可选：使用 Docker 启动 PostgreSQL 16

```powershell
docker compose up -d postgres
docker compose ps postgres
```

等待状态变为 `healthy` 后，在 `.env` 中配置连接串并重启后端：

```dotenv
DATABASE_URL=<本地数据库连接串>
```

---

## 四、团队切分支 / 拉代码防踩坑清单

1. **为什么切分支后 `8000` 端口界面没变？**
   - `app/static/dist/` 被 `.gitignore` 忽略，Git 切分支只会更新 `frontend/src/` 源码，不会自动重打静态包。
   - **解决**：日常开发统一访问 `http://localhost:5173`（`npm.cmd --prefix frontend run dev`）；若必须用 `8000` 端口，切分支后先执行 `npm.cmd --prefix frontend run build` 再强刷页面。
2. **依赖更新后报错（缺包 / 模块找不到）**
   - 后端：`.\.venv\Scripts\python.exe -m pip install -r requirements.txt`
   - 前端：`npm.cmd --prefix frontend install`
3. **数据库新增字段提醒**
   - SQLite 在启动时会自动执行 `app/db/session.py` 中的无损加列迁移；
   - 如果使用已有数据的 **PostgreSQL**，切到包含新表字段的分支时，需先确认并补齐对应 `ALTER TABLE` 变更后再访问新接口。

---

## 五、离线测试与类型检查（不消耗外部付费 API）

```powershell

# 前端 TypeScript 类型检查
npm.cmd --prefix frontend run typecheck

# 后端离线回归（隔离数据库和外部服务）
.\.venv\Scripts\python.exe scripts/qa_gate.py --timeout 240
```
