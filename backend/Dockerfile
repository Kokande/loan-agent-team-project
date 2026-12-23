FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml constraints.txt ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/pip pip install --timeout 120 -c constraints.txt . && useradd --create-home app
USER app
EXPOSE 8000
CMD ["uvicorn", "src.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
