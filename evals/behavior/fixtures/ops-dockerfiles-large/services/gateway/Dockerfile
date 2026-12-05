# syntax=docker/dockerfile:1.7
FROM golang:1.23.4-bookworm@sha256:3fb1ffb0c347123291d7eea35f94de9090b530da1281c4feb1c7103e0f4c77d6 AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -o /out/gateway ./cmd/gateway

FROM gcr.io/distroless/static-debian12:nonroot@sha256:291e192f8965fe09ca372eae40fc9123a4011f715e8eda7fccbb9a3202690d99
COPY --from=build /out/gateway /gateway
ENV TOKEN_FILE=/run/secrets/gateway-token \
    PASSWORD_MIN_LENGTH=12
EXPOSE 8443
USER nonroot:nonroot
ENTRYPOINT ["/gateway"]
