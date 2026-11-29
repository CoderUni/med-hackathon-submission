# 日间化疗输液调配 - 全流程状态管理与智能预警系统

面向医院日间化疗中心与 PIVAS（静脉用药调配中心）的全流程处方状态追踪、院内/外购药智能分流提醒与超时预警系统。

## 系统架构（4 容器 Docker Compose）

1. **`db` (`postgres:16-alpine`)**：持久化存储 `prescriptions`、`prescription_items`、`progress_logs` 三张核心表。
2. **`backend` (Python 3.11 + Flask + SQLAlchemy + XGBoost)**：提供全流程状态机、自动拆方、等待时间预测接口及超时预警查询；首次启动自动建表并写入 6 条脱敏演示数据。
3. **`frontend` (React 18 + TypeScript + Vite + Tailwind CSS + TanStack Query v5 + Nginx)**：医护工作台（开方、全流程看板、智能预警中心）与患者手机端扫码查询页，3 秒自动轮询同步。
4. **`traefik` (`traefik:v3.2`)**：统一入口监听 `80` 端口，`/api/*` 路由至 `backend:5000`，其余路径 `/` 路由至 `frontend:80`。

## 快速启动

```bash
cp .env.example .env   # 可选：自定义数据库口令或端口
docker compose up --build -d
```

启动完成后访问：
- **医护处方全流程看板**：http://localhost/doctor/dashboard
- **医护开具化疗处方**：http://localhost/doctor/prescribe
- **智能超时预警中心**：http://localhost/doctor/notifications
- **患者扫码进度查询**：http://localhost/patient
- **健康检查 API**：http://localhost/api/health

## 接入真实 XGBoost 模型

将训练好的模型文件放置于 `./backend/models/`（已挂载至容器内 `/app/models`）：
- `model_checkin_to_verify.json`（用于阶段 `40` / `51` 院内流程等待时间预测）
- `model_compound_to_verify.json`（用于阶段 `64` 外购药 PIVAS 配置等待时间预测）

未放置模型文件时，系统会自动回退至确定性临床队列估算逻辑（`model_source: "stub"`），便于本地演示与随时切换真实模型（`model_source: "xgboost"`）。

## DigitalOcean + Cloudflare 部署建议

- 在 `.env` 中配置强随机 `POSTGRES_PASSWORD` 与受信任的 `CORS_ORIGINS`。
- 若宿主机需自定义端口或通过 Cloudflare Tunnel 反向代理，可调整 `.env` 中的 `HTTP_PORT`。

## 回归检查

安装现有依赖后，在仓库根目录运行后端检查（使用内存 SQLite，不连接业务数据库）：

```bash
python -m unittest discover -s backend/tests -v
```

在 `frontend` 目录运行页面错误状态、日期检查与生产构建：

```bash
npm test
npm run build
```
