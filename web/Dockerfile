FROM node:24.24.0-bookworm-slim AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1 FB_DOCKER=1
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY app/ ./app/
COPY next.config.mjs tsconfig.json ./
RUN npm run build

FROM node:24.24.0-bookworm-slim
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3181 NODE_ENV=production
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
CMD ["node", "server.js"]
