FROM node:22-bookworm-slim AS dashboard
WORKDIR /src
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci
COPY dashboard/ .
RUN npm run build

FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN groupadd --gid 10001 pisko && useradd --uid 10001 --gid 10001 --no-create-home pisko
COPY requirements-server.txt .
RUN pip install -r requirements-server.txt
COPY pisko/ ./pisko/
COPY migrations/ ./migrations/
COPY alembic.ini .
COPY deploy/render_start.py ./render_start.py
COPY --from=dashboard /src/dist ./dashboard/dist
USER 10001:10001
CMD ["python", "/app/render_start.py"]
