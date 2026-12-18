# context = корень репозитория (см. docker-compose.yml: app.build.context: ".")
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app:/app/app"
WORKDIR /app
COPY pyproject.toml uv.lock ./
# dev-группа нужна: make test выполняется внутри этого контейнера.
# extra otel — опциональный экспорт спанов (включается OTEL_ENABLED=1, профиль traces).
RUN uv sync --locked --extra otel
COPY . .
CMD ["uvicorn", "main:app", "--app-dir", "app", "--host", "0.0.0.0", "--port", "8080"]
