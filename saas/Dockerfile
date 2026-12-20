FROM node:24-bookworm-slim AS base
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
RUN apt-get update && apt-get install -y --no-install-recommends openssl && rm -rf /var/lib/apt/lists/*

# Optional, temporary PaaS app for migrations inside the tenant network.
FROM base AS migrate
COPY package*.json ./
RUN node -e "const p = require('./package.json'); \
    p.dependencies = { prisma: p.devDependencies.prisma, dotenv: p.dependencies.dotenv }; \
    delete p.devDependencies; \
    require('fs').writeFileSync('package.json', JSON.stringify(p))" \
    && npm ci --no-fund --no-audit
COPY prisma/ ./prisma/
COPY prisma.config.ts scripts/paas-migrate.mjs ./
ENV PORT=3000 CHECKPOINT_DISABLE=1
USER node
EXPOSE 3000
CMD ["node","paas-migrate.mjs"]

FROM base AS build
COPY package*.json ./
RUN npm ci --no-fund --no-audit
COPY . .
ARG DEPLOYMENT_ID
RUN npm run build

FROM node:24-bookworm-slim AS runtime
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000 NODE_OPTIONS=--max-old-space-size=256
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 CMD node -e "fetch('http://127.0.0.1:'+process.env.PORT+'/api/health').then(r=>process.exit(r.ok?0:1))"
CMD ["node","server.js"]
