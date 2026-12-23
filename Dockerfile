# syntax=docker/dockerfile:1
#
# 실행 전용 이미지(이미지 안에서 컴파일하지 않음): 상용 도구만 설치하고, **미리 컴파일한 Linux 단일 바이너리**를 넣는다.
# 바이너리는 CI 의 binaries job 이 크로스 컴파일하며(순수 Go, QEMU 없음), 목표 아키텍처별로
# 빌드 컨텍스트의 dist/<TARGETARCH>/artex 에 둔다. 이렇게 하면 다중 아키텍처 빌드에서 arm64 는 apt 계층만
# 에뮬레이션하면 되고, Next/Go 컴파일은 더 이상 에뮬레이션하지 않아 훨씬 빠르다.
#
# 로컬에서 이미지를 수동으로 빌드할 때는 먼저 바이너리를 직접 준비한다:
#   cd web && npm run build:static && cd ..
#   mkdir -p server/webui && cp -r web/out server/webui/dist
#   CGO_ENABLED=0 GOARCH=amd64 go build -tags embedui -o dist/amd64/artex ./cmd/artex
#   docker build -t artex:local .
FROM python:3.12-slim-bookworm
ARG TARGETARCH
# 상용 도구: ripgrep / curl / vim 에 더해 recon 에 자주 쓰는 도구 묶음(필요에 따라 추가·삭제).
# Node 는 NodeSource 에서 20.x 를 설치한다: bookworm 기본 apt nodejs 는 18 이고, Playwright 는 >=20 을 요구한다.
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates ripgrep curl wget vim git jq unzip tar \
      dnsutils iputils-ping netcat-openbsd inetutils-telnet whois nmap bubblewrap \
      sqlmap \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*
# Recon binaries the arsenal's binary-kind tools need (ffuf, httpx, nuclei,
# subfinder). The image is runtime-only (no Go toolchain), so these are fetched as
# prebuilt release binaries for the target arch. The latest linux_<arch> asset is
# resolved via the GitHub API (needs api.github.com + the release-asset hosts in the
# egress allowlist; in a token-less build this relies on GitHub's unauthenticated
# API). Pin TOOL tags via a build ARG if you need reproducible images.
RUN set -eux; \
    arch="${TARGETARCH:-amd64}"; \
    for repo in projectdiscovery/httpx projectdiscovery/nuclei projectdiscovery/subfinder; do \
      bin="${repo#*/}"; \
      url="$(curl -fsSL --retry 3 "https://api.github.com/repos/${repo}/releases/latest" \
             | jq -r --arg a "linux_${arch}.zip" '.assets[] | select(.name|endswith($a)) | select(.name|test("sdk")|not) | .browser_download_url' | head -1)"; \
      test -n "$url"; \
      curl -fsSL --retry 3 "$url" -o /tmp/t.zip; unzip -o /tmp/t.zip "$bin" -d /usr/local/bin; rm -f /tmp/t.zip; \
      chmod +x "/usr/local/bin/${bin}"; \
    done; \
    furl="$(curl -fsSL --retry 3 'https://api.github.com/repos/ffuf/ffuf/releases/latest' \
            | jq -r --arg a "linux_${arch}.tar.gz" '.assets[] | select(.name|endswith($a)) | .browser_download_url' | head -1)"; \
    test -n "$furl"; \
    curl -fsSL --retry 3 "$furl" -o /tmp/ffuf.tgz; tar -xzf /tmp/ffuf.tgz -C /usr/local/bin ffuf; rm -f /tmp/ffuf.tgz; chmod +x /usr/local/bin/ffuf
# Wordlists the kit's fuzzing/JWT tools resolve under /opt/wordlists (default
# common.txt). A minimal set is baked in; mount a fuller SecLists over /opt/wordlists
# for broader coverage.
RUN set -eux; mkdir -p /opt/wordlists; \
    base="https://raw.githubusercontent.com/danielmiessler/SecLists/master"; \
    curl -fsSL --retry 3 "$base/Discovery/Web-Content/common.txt" -o /opt/wordlists/common.txt; \
    curl -fsSL --retry 3 "$base/Discovery/DNS/subdomains-top1million-5000.txt" -o /opt/wordlists/subdomains-5000.txt
# Playwright MCP 와 CLI 를 전역으로 미리 설치한다(런타임에 npx 로 네트워크 다운로드하지 않도록).
# @playwright/mcp: browser MCP 는 `npx @playwright/mcp` 로 바로 실행한다(전역 설치 완료, -y/@latest 불필요).
# @playwright/cli: playwright-cli 를 제공하며, 설치 후 --help 로 실행 가능 여부를 확인한다.
# 다음으로 playwright(브라우저 관리 제공)를 설치하고, --with-deps 로 chromium 과 그 시스템 의존성을 미리 깔아 둔다.
# 이렇게 하면 컨테이너 안의 MCP/CLI 가 최초 기동 시 바로 쓸 수 있고, 브라우저를 네트워크로 내려받지 않는다.
RUN npm install -g @playwright/mcp@latest @playwright/cli@latest playwright@latest \
    && playwright-cli --help \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
# 미리 컴파일한 해당 아키텍처 바이너리(dist/amd64/artex 또는 dist/arm64/artex)
COPY dist/${TARGETARCH}/artex /app/artex
# 감시 기동 스크립트: 프로세스 종료 후 종료 코드에 따라 다시 띄울지 결정하며, 화면의 원클릭 업데이트가 이 스크립트로 교체를 완료한다.
# 이 스크립트는 동시에 SIGTERM 을 artex 로 전달하는 일도 맡는다: docker stop 은 신호를 PID 1 에만 보내므로,
# 전달하지 않으면 artex 가 신호를 받지 못해 우아한 종료를 못 하고 10 초 뒤 SIGKILL 로 강제 종료된다.
COPY start.sh /app/start.sh
RUN chmod +x /app/artex /app/start.sh
COPY skills/ /app/skills/
# c2-adapters MCP preset runs `python3 /opt/artex-c2/c2_mcp_server.py` with
# ARTEX_C2_CONFIG=/opt/artex-c2/c2-config.json (disabled by default; the operator
# supplies c2-config.json). Vendor the C2 adapter sources where the preset expects.
COPY c2/ /opt/artex-c2/
# data/(SQLite + jwt.key) 영속화 지점
VOLUME ["/app/data"]
EXPOSE 8787 8788
ENTRYPOINT ["/app/start.sh"]
CMD ["-addr", ":8787", "-proxy", ":8788"]
