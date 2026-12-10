# Browser automation layer for quality control containers only.
RUN npx --yes playwright --version \
 && npx --yes playwright install --with-deps chromium \
 && npm install -g @playwright/cli
