# 注意：不要加 `# syntax=docker/dockerfile:1`。
# 那行会让构建器先从 Docker Hub 拉 dockerfile 前端镜像，
# 在创空间的构建网络里可能拉不到导致整次构建失败；本文件也没用到任何高级语法。

# ---------- 阶段 1：构建前端 ----------
# 用独立的 node 镜像构建，产物是纯静态文件；最终镜像里不会留下 node_modules。
FROM node:20-slim AS frontend
WORKDIR /build
# 走国内镜像源，规避构建机访问 registry.npmjs.org 慢/超时（npm 10 会按此配置重写 lockfile 里的域名）
RUN npm config set registry https://registry.npmmirror.com
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---------- 阶段 2：运行时 ----------
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 先装依赖，利用构建缓存：只改业务代码时不会重装依赖
# 走国内 PyPI 镜像，避免构建机访问 pypi.org 超时；如需官方源，删掉 --index-url 参数即可
COPY backend/requirements.txt ./backend/requirements.txt
RUN python -m pip install --no-cache-dir \
        --index-url https://mirrors.aliyun.com/pypi/simple/ \
        -r backend/requirements.txt

COPY backend/ ./backend/
# 逆向 Agent 以库方式调用，需要源码在镜像里与 backend 保持同级布局；
# 没装 mcp SDK 也能用（只导入 media/vision/exports）
COPY reverse-storyboard-mcp/src ./reverse-storyboard-mcp/src
COPY --from=frontend /build/dist ./frontend/dist

WORKDIR /app/backend

# ModelScope 将 /mnt/workspace 作为持久卷；数据库与用户图片必须写入此目录。
# 本地 docker-compose 会覆盖为 /data 下的路径，并挂载 ./data。
ENV APP_DB_URL=sqlite:////mnt/workspace/data/recut.db \
    APP_UPLOAD_DIR=/mnt/workspace/uploads

# 创空间固定使用 7860；PORT 可覆盖，方便本机跑别的端口
ENV PORT=7860
# 创空间的公开来源由部署侧显式指定，其他域名通过同名环境变量覆盖。
ENV APP_ALLOWED_ORIGINS=https://phantomcatqaq-recut-agent.ms.show,http://localhost:5173,http://127.0.0.1:5173
EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:7860/api/health', timeout=4)"

# 必须监听 0.0.0.0，否则平台的端口探测连不上。
# --proxy-headers：创空间前面有一层反向代理，需要它才能拿到真实的协议与 Host。
# --root-path：有些平台不剥掉访问前缀（/studios/<用户>/<空间名>/），
#   此时把前缀写进 APP_ROOT_PATH，路由才会按根路径匹配；平台已剥前缀时留空即可。
CMD ["sh", "-c", "exec python -m uvicorn main:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips=* --root-path \"${APP_ROOT_PATH:-}\""]
