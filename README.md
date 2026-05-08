# 顾客声音数据分析平台

技术栈固定为 `FastAPI + SQLite + SSE + Streamlit`。

## Windows Cmd 启动

首次安装依赖：

```cmd
cd /d C:\Users\sunyiling\customer_voice_analytics
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

一键启动后端和前端：

```cmd
cd /d C:\Users\sunyiling\customer_voice_analytics
start_project.cmd
```

分别启动：

```cmd
start_backend.cmd
start_frontend.cmd
```

访问地址：

- 后端 API：`http://127.0.0.1:8000`
- 前端页面：`http://127.0.0.1:8501`

## 目录

- `backend/` FastAPI 后端、SQLite 模型、清洗/聚合/导出服务
- `frontend/` Streamlit 多页面前端
- `tests/` 冒烟测试
- `docs/` 手工联调清单
- `data/` SQLite 数据库目录
- `exports/` 报告导出目录
- `output/` 上传、清洗状态、运行日志目录

完整项目清单见 `PROJECT_MANIFEST.md`。
页面视觉规范见 `DESIGN.md`，当前前端样式已按 Verdana Health 设计系统统一实现。

## 页面

1. 数据导入与清洗：`http://127.0.0.1:8501/import`
2. 可视化看板：`http://127.0.0.1:8501/dashboard`
3. AI 分析报告：`http://127.0.0.1:8501/report`

## 说明

- 数据库默认写入 `./data/voc_analytics.db`
- 导出文件写入 `./exports/report_exports`
- 清洗、洞察生成、通知通过 SSE / 轮询方式推送到前端
- 报告热力表已改为纯 HTML/CSS 渲染，不再依赖 `matplotlib`
