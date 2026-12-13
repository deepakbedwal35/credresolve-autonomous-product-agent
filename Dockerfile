FROM python:3.13-slim

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -q -r requirements.txt
COPY . .

# Fix attempts use git worktrees, so the image needs a repository; then seed the sandbox data.
RUN git init -q && git add -A && git -c user.name=build -c user.email=build@localhost commit -qm image \
 && cd sandbox && python -m collectpro.seed

ENV OPSPILOT_DATA=/app/opspilot_data
EXPOSE 8000
# Railway (and most hosts) pass the port in $PORT; 8000 locally.
CMD ["sh", "-c", "uvicorn opspilot.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
