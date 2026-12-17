FROM nginx:1.27-alpine
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY index.html /usr/share/nginx/html/index.html
# Only substitute our own variables, never nginx's ($uri, $1, ...)
ENV NGINX_ENVSUBST_FILTER=^(GITEA|IMPORTER|APP)_
COPY favicon.svg manifest.webmanifest share.js sw.js /usr/share/nginx/html/
COPY icons/*.png /usr/share/nginx/html/icons/
# Login check before nginx starts (fail fast without a password)
COPY docker-entrypoint.d/10-check-auth.sh /docker-entrypoint.d/
RUN chmod 755 /docker-entrypoint.d/10-check-auth.sh
