# Glama 收录用 Dockerfile：构建后启动本地 stdio MCP 服务
# 约束：CMD 必须是本地进程启动（不能含 URL）；服务启动后须能响应
# initialize / tools/list 内省。wengu 纯标准库零依赖，pip install 无外部拉取。
FROM python:3.12-slim

WORKDIR /app

COPY . .

RUN pip install --no-cache-dir .

# wengu-mcp 即 wengu_mcp.py 的 stdio 入口（纯标准库 JSON-RPC 2.0 循环）
CMD ["wengu-mcp"]
