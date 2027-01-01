# The two small apps: office on 5200, site on 5300. Build the pages first: npx vite build -c vite.simple.config.ts
FROM python:3.12-slim
WORKDIR /app
COPY simple/serve.py simple/serve.py
COPY dist-simple dist-simple
ENV SIMPLE_HOST=0.0.0.0 SIMPLE_CACHE=/data PYTHONUNBUFFERED=1
RUN useradd -r app && mkdir /data && chown app /data
USER app
VOLUME /data
CMD ["python", "simple/serve.py", "5200", "5300"]
