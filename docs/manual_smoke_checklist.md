# VOC 平台联调与手工验收清单

## 1. 启动

1. 安装运行依赖：`pip install -r requirements.txt`
2. 安装测试依赖：`pip install -r requirements-dev.txt`
3. 启动后端：`uvicorn backend.app.main:app --reload --port 8000`
4. 启动前端：`streamlit run frontend/Home.py`

## 2. 自动化冒烟测试

```bash
pytest tests/test_backend_smoke.py tests/test_task_services.py
```

## 3. 页面 1 联调

1. 上传 48 字段 Excel/CSV
2. 完成字段映射
3. 观察 7 步清洗进度
4. 检查原始/清洗后预览和情感对比
5. 检查历史任务列表

## 4. 页面 2 联调

1. 切换顶部筛选器
2. 检查 5 个业务 Tab
3. 检查 6 类分析方法区块
4. 验证各类 expander 下钻

## 5. 页面 3 联调

1. 检查关键指标摘要和典型评论
2. 点击“生成洞察”
3. 观察 SSE 进度和 8 类洞察结果
4. 测试“重新生成”“编辑模式”
5. 导出 PDF、CSV、图片

## 6. 系统通知

1. 触发导入、洞察、导出任务
2. 检查 toast 和最近 10 条通知

## 7. 已知风险

- 当前会话无法直接运行终端命令，所以本地仍需实际启动验证
- WeasyPrint / Pillow 缺失时 PDF 或图片导出会失败
- Streamlit 版本过低时 `st.pills` / `st.fragment` 可能不可用
