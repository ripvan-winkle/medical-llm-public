# Medical LLM

Medical LLM 是一个医学问答与资料检索项目。此仓库发布前端 React/Vite 源码、后端 FastAPI 源码，以及本地开发配置和数据库迁移。发布内容基于 2026 年 12 月 2 日的项目快照。评估语料、第三方论文、模型权重和内部部署材料需从各自的授权来源获取。

## 本地开发

准备 Python 3.11、Node.js 22 和 Docker Compose。以下命令从仓库根目录执行。

```sh
cp .env.example .env
cp medical-ai-web/.env.example medical-ai-web/.env
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

编辑根目录 `.env`，为 `SECRET_KEY` 填写至少 32 字符的独立随机值，例如用 `python -c 'import secrets; print(secrets.token_hex(32))'` 生成。为本地 MySQL 设置独立密码。只查看界面或健康接口时，可先设置 `MEMBER_CHAT_ENABLED=false` 和 `PROTECTED_RAG_ENABLED=false`。

```sh
docker compose up -d mysql redis
cd medical-ai-service
python -m alembic upgrade head
MEDICAL_LOCAL_PORT=8001 python -m app.single_worker_server
```

在另一个终端从仓库根目录启动前端。

```sh
cd medical-ai-web
npm ci
npm run dev
```

前端开发地址为 `http://localhost:5173`，后端就绪接口为 `http://127.0.0.1:8001/health/ready`。启用问答或资料检索需要自行配置模型服务、数据源和索引。本项目供开发与研究使用。
