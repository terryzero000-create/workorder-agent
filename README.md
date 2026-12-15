# 工单助手

FastAPI 接收问题，LangGraph 选择工具，Spring Boot 查询或更新 MySQL。聊天页面与 API 由同一个 FastAPI 进程提供。

## 本地启动

1. 启动 MySQL 并确保 Spring Boot 配置指向已有数据库。在后端进程的环境中设置 `SPRING_DATASOURCE_PASSWORD`，按需设置 `SPRING_DATASOURCE_URL` 和 `SPRING_DATASOURCE_USERNAME`。
2. 在 `workorder-system` 目录用 JDK 21 运行 `.\mvnw.cmd spring-boot:run`，或在 IDE 里启动 `WorkorderSystemApplication`。启动时会用 `schema.sql` 补建工单和草稿表。已有工单表及数据会保留。
3. 在 `workorder-agent` 目录把 `.env.example` 复制为 `.env`，填写 `LLM_MODEL`、`LLM_BASE_URL` 和 `LLM_API_KEY`。后端默认使用 `http://127.0.0.1:8080`，自定义地址用 `WORKORDER_API_BASE_URL`。`.env` 由 Git 忽略。
4. 在 `workorder-agent` 目录运行 `uv run uvicorn app.main:app`，打开 [聊天页面](http://127.0.0.1:8000/) 或 [API 调试页面](http://127.0.0.1:8000/docs)。

页面用于本机试用。所有工单由同一套本地接口提供，部署给其他用户前需要接入身份认证和按用户授权。

## 可以试的问题

- 1 号工单是什么状态？
- 有多少条高优先级的处理中工单？列出前 5 条。
- 帮我报修，会议室的投影仪无法开机。

报修会生成一个待确认的草稿。点击「确认建单」后，后端才创建工单。未确认的草稿 30 分钟后过期，重复确认返回第一次创建的工单编号。聊天记录保存在当前页面。

## 回归测试

在 Agent 目录执行 `uv run python -m unittest discover -s tests -v`。测试使用模拟模型和模拟工单接口，可以离线运行。
