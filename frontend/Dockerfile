# syntax=docker/dockerfile:1

# ---------- base: Node.js + зависимости ----------
FROM node:22-alpine AS base
WORKDIR /app
COPY package*.json ./
RUN --mount=type=cache,target=/root/.npm npm ci
COPY . .

# ---------- builder: сборка SPA ----------
FROM base AS builder
ARG VITE_API_URL=/api
ENV VITE_API_URL=${VITE_API_URL}
RUN npm run build

# ---------- prod: nginx + собранный SPA (собирается с target: prod) ----------
FROM nginx:1.27-alpine AS prod

COPY --from=builder /app/dist /usr/share/nginx/html
COPY docker/nginx-http.conf.template /etc/nginx/custom-templates/nginx-http.conf.template
COPY docker/nginx-https.conf.template /etc/nginx/custom-templates/nginx-https.conf.template
COPY docker/entrypoint.sh /docker-entrypoint-custom.sh
RUN sed -i 's/\r$//' /docker-entrypoint-custom.sh && chmod +x /docker-entrypoint-custom.sh

ENV NGINX_MODE=http \
    SERVER_NAME=_ \
    SSL_CERT_DOMAIN= \
    BACKEND_HOST=backend

EXPOSE 80 443
ENTRYPOINT ["/docker-entrypoint-custom.sh"]
CMD ["nginx", "-g", "daemon off;"]

# ---------- dev: Vite dev server (последний этап = цель по умолчанию для docker-compose.yml) ----------
FROM base AS dev
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
