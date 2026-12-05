# syntax=docker/dockerfile:1
FROM node:20-bookworm AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:latest
ARG NPM_TOKEN=npm_synthetic9f3k2jd8s7a6q5w4e3r2t1y0
ENV NODE_ENV=production
WORKDIR /app
RUN apt-get update
RUN apt-get install -y curl tini
ADD https://downloads.example.com/agent/agent-linux-amd64 /usr/local/bin/agent
RUN curl -fsSL https://get.example.com/setup.sh | bash
COPY --from=build /src/dist ./dist
COPY --from=build /src/package.json ./package.json
RUN chmod -R 777 /app
EXPOSE 3000
CMD node dist/server.js
