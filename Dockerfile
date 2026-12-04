# Gmail AI Auto-Labeler - container image (Week 11)
FROM python:3.13-slim

# No .pyc files, and print logs straight away instead of holding them back
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# A normal user, not root: if the app were ever broken into, it has fewer rights
RUN useradd --create-home --uid 1000 app
WORKDIR /home/app

# Install the libraries first. This layer is rebuilt only when requirements.txt changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only the application code. Secrets, the database and tokens are NOT copied (see .dockerignore).
COPY app ./app
COPY run_api.py run_scheduler.py ./
RUN mkdir -p data logs && chown -R app:app /home/app
USER app

# 0.0.0.0 = reachable from outside the container (the host maps the port). Keys come from the
# host's secret settings as environment variables, never from files in the image.
ENV API_HOST=0.0.0.0 RUN_SCHEDULER=true
EXPOSE 10000

HEALTHCHECK --interval=60s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','8000'), timeout=4)"

# One process, one worker: the scheduler runs inside it
CMD ["python", "run_api.py"]
