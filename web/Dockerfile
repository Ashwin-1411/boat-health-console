# nginx that runs as a non-root user and listens on 8080
FROM nginxinc/nginx-unprivileged:1.27.3-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html app.js /usr/share/nginx/html/
