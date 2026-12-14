# Builds the analyst / security-operations dashboard and serves it with nginx, proxying /api to the LII API.
FROM node:22-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine
COPY frontend/nginx.conf.template /etc/nginx/templates/default.conf.template
ENV LII_API_UPSTREAM=http://lii-api:8000 \
    NGINX_ENVSUBST_FILTER=^LII_
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
