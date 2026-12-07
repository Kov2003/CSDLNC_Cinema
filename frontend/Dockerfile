FROM node:24.23.0-bookworm-slim AS build

WORKDIR /app
RUN npm install --global --no-audit --no-fund pnpm@11.25.0
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile

COPY index.html tsconfig.json vite.config.mjs ./
COPY public/ ./public/
COPY src/ ./src/
RUN pnpm build

FROM nginx:1.30.8-alpine3.24

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist/ /usr/share/nginx/html/
