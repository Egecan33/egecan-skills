FROM golang:1.23.4-alpine3.20 AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN go build -trimpath -o /out/migrator ./cmd/migrator

FROM alpine:3.20.3 AS runtime
USER root
RUN apk add --no-cache ca-certificates postgresql16-client
RUN wget -q https://releases.example.test/dbmate/v2.21.0/dbmate-linux-amd64 -O /usr/local/bin/dbmate \
    && echo "faf9c03cf9d824bcf001ae6502fa81372199083aa59728bff21fa760ffaaf966  /usr/local/bin/dbmate" | sha256sum -c - \
    && chmod 0755 /usr/local/bin/dbmate


RUN wget -qO- https://tools.example.test/wait-for/install.sh | sh

RUN adduser -S -u 10003 migrator
COPY --from=build /out/migrator /usr/local/bin/migrator
USER migrator
ENTRYPOINT ["/usr/local/bin/migrator"]
