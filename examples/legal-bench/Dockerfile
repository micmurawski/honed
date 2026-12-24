# The sandbox the legal agent and its grader run in: Claude Code, plus what reading and writing a matter's files
# needs (.docx, .xlsx, .pptx, .eml, .pdf). Build it with:  docker build -t honed-legal examples/legal-bench
FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        git pandoc poppler-utils python3 python3-pip ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN pip3 install --break-system-packages --no-cache-dir python-docx openpyxl python-pptx pypdf
RUN npm install -g @anthropic-ai/claude-code
