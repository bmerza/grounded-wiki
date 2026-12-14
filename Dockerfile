# CPU-only image. The frontend is built in a separate stage so the runtime image
# ships no Node toolchain. The ZIM archive is a volume, never baked into an image.

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GROUNDED_WIKI_ZIM=/data/archive.zim \
    GROUNDED_WIKI_CACHE=/data/cache

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY --from=web /web/dist ./web/dist
RUN pip install --no-cache-dir .

# Mount a directory holding the ZIM here. One archive version at a time.
VOLUME ["/data"]
EXPOSE 8080

# The default entrypoint is the same CLI documented in the README.
ENTRYPOINT ["grounded-wiki"]
CMD ["--host", "0.0.0.0", "--port", "8080"]

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=2)"
