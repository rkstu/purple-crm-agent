# Baseline CRM Purple Agent
# A2A-compliant Purple Agent for CRM task execution

FROM python:3.12-slim-bookworm

# Install curl for healthcheck and uv
RUN apt-get update && apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/* && \
    pip install uv

# Create non-root user
RUN useradd -m agent
USER agent
WORKDIR /home/agent

# Copy dependency files
COPY --chown=agent:agent pyproject.toml README.md ./
COPY --chown=agent:agent uv.lock ./

# Copy source code
COPY --chown=agent:agent src src

# Copy database files
COPY --chown=agent:agent data data

# Install dependencies
RUN uv sync --locked

# Environment
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Expose A2A port (different from green agent)
EXPOSE 9010

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s \
    CMD curl -f http://localhost:9010/.well-known/agent.json || exit 1

# A2A-compliant entrypoint
ENTRYPOINT ["uv", "run", "src/server.py"]
CMD ["--host", "0.0.0.0", "--port", "9010"]
