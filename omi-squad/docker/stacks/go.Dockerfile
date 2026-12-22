# Go toolchain
ARG GO_VERSION=1.25.5
RUN curl -fsSL "https://go.dev/dl/go${GO_VERSION}.linux-$(dpkg --print-architecture).tar.gz" | tar -C /usr/local -xz
ENV PATH="/usr/local/go/bin:/usr/local/bin:/home/node/go/bin:${PATH}"

# golangci-lint, pinned and checksum-verified per architecture.
ARG GOLANGCI_LINT_VERSION=v2.16.0
ARG GOLANGCI_LINT_SHA256_AMD64=9bb2f6f4a1d527a30f4dbf185efcb6435e86578f3bef62eb0a476467ca15e758
ARG GOLANGCI_LINT_SHA256_ARM64=528fd13315d32c624407cbd1f8e0193cbb469c3911ff5c998fbc5a40091e1066
RUN arch="$(dpkg --print-architecture)" \
 && case "$arch" in \
      amd64) sha256="${GOLANGCI_LINT_SHA256_AMD64}" ;; \
      arm64) sha256="${GOLANGCI_LINT_SHA256_ARM64}" ;; \
      *) echo "unsupported architecture: $arch" >&2; exit 1 ;; \
    esac \
 && archive="golangci-lint-${GOLANGCI_LINT_VERSION#v}-linux-${arch}.tar.gz" \
 && curl -fsSL -o "/tmp/${archive}" "https://github.com/golangci/golangci-lint/releases/download/${GOLANGCI_LINT_VERSION}/${archive}" \
 && echo "${sha256}  /tmp/${archive}" | sha256sum -c - \
 && tar -C /tmp -xzf "/tmp/${archive}" \
 && install -m 0755 "/tmp/golangci-lint-${GOLANGCI_LINT_VERSION#v}-linux-${arch}/golangci-lint" /usr/local/bin/golangci-lint \
 && rm -rf "/tmp/${archive}" "/tmp/golangci-lint-${GOLANGCI_LINT_VERSION#v}-linux-${arch}"
