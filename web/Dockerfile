# Stage 1: build the page. Needs the internet once, at build time. Nothing is fetched at run time.
FROM node:22.20.0-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY index.html tsconfig.json vite.config.ts ./
COPY src ./src
# npm test must really run the .ts tests: Node before 22.18 does not, and used to report "tests 0" and pass
RUN npm test && npm run build

# Stage 2: nginx that runs as a non-root user and listens on 8080
FROM nginxinc/nginx-unprivileged:1.27.3-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
