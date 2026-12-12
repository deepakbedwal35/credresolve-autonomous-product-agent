FROM python:3.13-slim

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . .

# Fix attempts use git worktrees, so the image needs a repository.
RUN git init -q && git add -A && git -c user.name=build -c user.email=build@localhost commit -qm image

# Sandbox app (the system under investigation) in its own environment.
RUN python -m venv sandbox/.venv \
 && sandbox/.venv/bin/pip install -q -e "sandbox[dev]" \
 && cd sandbox && .venv/bin/python -m collectpro.seed

# OpsPilot
RUN pip install -q -e ".[dev]" tzdata

ENV OPSPILOT_DATA=/app/opspilot_data
EXPOSE 8000
CMD ["uvicorn", "opspilot.app:app", "--host", "0.0.0.0", "--port", "8000"]
