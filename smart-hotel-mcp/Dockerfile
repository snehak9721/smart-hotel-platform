FROM python:3.11-slim
WORKDIR /app
COPY mcp_server/requirements.txt mcp_server/requirements.txt
COPY chat_service/requirements.txt chat_service/requirements.txt
RUN pip install --no-cache-dir -r mcp_server/requirements.txt -r chat_service/requirements.txt
COPY mcp_server/ mcp_server/
COPY chat_service/ chat_service/
WORKDIR /app/chat_service
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "5004"]
