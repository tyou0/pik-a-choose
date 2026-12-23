FROM golang:1.26.10-bookworm@sha256:23ce71337b726608afb1bc00986e630a05034a87a87ea1fc2cd1ae5cf33387eb AS build
ENV GOMAXPROCS=4
WORKDIR /src
COPY . .
RUN CGO_ENABLED=1 go build -p 4 -trimpath -ldflags='-s -w' -o /out/cli-proxy-api ./cmd/server
WORKDIR /src/pik-plugin
RUN CGO_ENABLED=1 go build -trimpath -buildmode=c-shared -o /out/plugins/pik-a-choose.so .
FROM debian:bookworm-slim@sha256:99c0b25c46d0214d5a2091092e7908907dcaecd6a962cde0ac700acee222b6f3
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=build /out/ /app/
WORKDIR /app
ENTRYPOINT ["/app/cli-proxy-api", "-config", "/runtime/proxy.json"]
