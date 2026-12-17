# Stage 0, "build-stage", based on Node + pnpm, to build and compile the backoffice
FROM public.ecr.aws/docker/library/node:20-alpine AS build-stage
RUN corepack enable && corepack prepare pnpm@10.30.3 --activate

WORKDIR /app

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml /app/

COPY backoffice/package.json /app/backoffice/
COPY packages/shared-form-ui/package.json /app/packages/shared-form-ui/
COPY packages/shared-events/package.json /app/packages/shared-events/
COPY packages/shared-theme/package.json /app/packages/shared-theme/

ENV NODE_ENV=development
RUN pnpm install --frozen-lockfile

COPY ./packages/shared-form-ui /app/packages/shared-form-ui
COPY ./packages/shared-events /app/packages/shared-events
COPY ./packages/shared-theme /app/packages/shared-theme
COPY ./backoffice /app/backoffice
ARG VITE_API_URL
ARG VITE_PORTAL_DOMAIN
ENV NODE_ENV=production

RUN pnpm --filter backoffice run build
# gzip -9 copies for nginx's gzip_static (see nginx.conf).
RUN node backoffice/scripts/precompress.mjs backoffice/dist


# Stage 1, based on Nginx, to have only the compiled app, ready for production with Nginx
FROM public.ecr.aws/docker/library/nginx:1.28-alpine

COPY --from=build-stage /app/backoffice/dist/ /usr/share/nginx/html

COPY ./backoffice/nginx.conf /etc/nginx/conf.d/default.conf
COPY ./backoffice/nginx-security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY ./backoffice/nginx-backend-not-found.conf /etc/nginx/extra-conf.d/backend-not-found.conf
