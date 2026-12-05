FROM node:22.11.0-alpine3.20
RUN apk add --no-cache tini
WORKDIR /srv/notifier

COPY . .
RUN npm ci --omit=dev

ADD docker/healthcheck.sh /usr/local/bin/healthcheck.sh

EXPOSE 3000
USER node
ENTRYPOINT ["/sbin/tini", "--"]
CMD node server.js
