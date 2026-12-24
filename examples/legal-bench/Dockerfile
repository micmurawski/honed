# The sandbox the legal agent and its grader run in: Claude Code, honed, and what reading and writing a matter's files
# needs (.docx, .xlsx, .pptx, .eml, .pdf), the tools of LAB's docx, pptx and xlsx skills included.
# Build it with:  docker build -t honed-legal examples/legal-bench
FROM node:22-bookworm-slim

# LibreOffice (soffice) converts and recalculates; poppler has pdftoppm; Chromium renders marp's slides.
RUN apt-get update && apt-get install -y --no-install-recommends \
        git curl ca-certificates python3 python3-pip poppler-utils \
        libreoffice-writer libreoffice-calc libreoffice-impress fonts-liberation chromium \
    && rm -rf /var/lib/apt/lists/*

# The release LAB uses. Its grader needs 3.5 or later, and the distribution's package is older.
ARG PANDOC=3.11
RUN curl -fsSL -o /tmp/pandoc.deb \
        "https://github.com/jgm/pandoc/releases/download/$PANDOC/pandoc-$PANDOC-1-$(dpkg --print-architecture).deb" \
    && dpkg -i /tmp/pandoc.deb && rm /tmp/pandoc.deb && pandoc --version

RUN pip3 install --break-system-packages --no-cache-dir \
        lxml python-docx diff-match-patch docxtpl python-pptx defusedxml "markitdown[docx,pptx,xlsx]" \
        openpyxl xlcalculator pypdf

RUN npm install -g pptxgenjs@4 @marp-team/marp-cli@4
# Scripts outside the global folder find pptxgenjs; Chromium's own sandbox does not start in honed's container.
ENV NODE_PATH=/usr/local/lib/node_modules CHROME_PATH=/usr/bin/chromium CHROME_NO_SANDBOX=1

# Pinned, so that a rebuilt image runs the same agent.
RUN npm install -g @anthropic-ai/claude-code@2.1.355 && claude --version
ENV DISABLE_AUTOUPDATER=1

# The honed the agent reflects with. The default is the release with this checkout's version number; the README says how
# to install a git reference or a wheel instead. (COPY needs one file that is always there: a wheel is optional.)
ARG HONED=honed==0.4.3
COPY Dockerfile *.whl /tmp/honed/
RUN cd /tmp/honed && pip3 install --break-system-packages --no-cache-dir "$HONED" && honed --version
