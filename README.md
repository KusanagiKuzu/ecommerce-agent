# AURA Agent · 本地启动

团队开发请先看[文档导航与当前交接](docs/README.md)和[项目约定](AGENTS.md)。

前后端联调及热更新见[双端口启动指南](STARTUP.md)。

以下命令适用于 Windows PowerShell。在项目根目录执行，即包含 `app`、`frontend` 和 `requirements.txt` 的文件夹。

## 日常启动

已经完成安装和前端构建时，只需运行以下命令。如果使用 Docker PostgreSQL，请先按下文启动数据库。

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

打开 [工作台](http://127.0.0.1:8000/) 或 [AI 助手](http://127.0.0.1:8000/assistant)。首次使用全新数据库且未自定义账号时，管理员为 `admin`，初始密码为 `admin123`。首次登录后请修改密码。在助手输入框键入 `/` 可选择技能。

保持终端运行，按 `Ctrl+C` 停止服务。后端直接提供已构建的 React 页面，无需另开前端服务。

按[技能用例与验收清单](docs/skill_scenarios.md)在独立测试库导入模拟经营数据，核对运营总览并试用 12 个助手角色。只体验文案技能时，可直接使用文中的商品卡和第 10～12 组提问。

## 首次安装

准备 Python 3.12、uv、Node.js 和 pnpm。新拉取的仓库不包含虚拟环境和前端构建产物。

```powershell
if (!(Test-Path .\.venv\Scripts\python.exe)) { uv venv --python 3.12 .venv }
uv pip install --python .\.venv\Scripts\python.exe -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
pnpm.cmd --dir frontend install --frozen-lockfile
npm.cmd --prefix frontend run build
```

打开本地 `.env`，按需配置后再执行上方启动命令。

- 使用 AI 对话和生成技能草稿时，填写 `DEEPSEEK_API_KEY`。真实模型和部分 MCP 查询可能计费。只做本地验证时可设 `SCHEDULER_ENABLED=0` 关闭定时任务。
- 本地默认使用 SQLite，`DATABASE_URL` 留空即可。首次启动会初始化 `electric_agent.db`。
- 团队部署前请设置独立的 `JWT_SECRET` 和管理员密码。不要提交 `.env`、密钥或数据库文件。

### 可选的 PostgreSQL 16

启动 Docker Desktop，在项目根目录运行以下命令。

```powershell
docker compose up -d postgres
docker compose ps postgres
```

等状态为 `healthy` 后，使用 Compose 默认配置时，在 `.env` 设置 `DATABASE_URL=postgresql+psycopg://ecommerce:ecommerce@127.0.0.1:5432/ecommerce_agent`。如已改动端口或账号，请同步调整连接串。修改 `.env` 后重启后端。切换数据库不会自动迁移原有数据。

## 更新与验收

- 更新 Python 依赖后重新执行上面的 `uv pip install` 命令。前端依赖变化时重新安装依赖。
- 更新前端代码、页面仍显示旧版或提示“前端尚未构建”时，运行 `npm.cmd --prefix frontend run build`，重启后端并刷新页面。
- 完成前端构建后，运行离线验收门禁。测试使用模拟服务，无需真实付费 API。

```powershell
.\.venv\Scripts\python.exe scripts/qa_gate.py
```
