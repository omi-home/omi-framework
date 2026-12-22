# Browser automation layer for quality control containers only.
# The agents run as `node`, not root: browsers go to a world-readable path (never /root),
# and playwright is pinned to the exact build @playwright/cli@0.1.25 bundles, so
# `npx --no-install playwright` and `playwright-cli` launch the same Chromium.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN npm install -g playwright@1.66.0-alpha-2026-11-18 @playwright/cli@0.1.25 \
 && playwright install --with-deps chromium \
 && chmod -R a+rX /ms-playwright \
 && npm cache clean --force \
 && rm -rf /var/lib/apt/lists/*
