# Shared controller, CDL backend: standard-library Python only. Build from labs/ (see ../docker-compose.yml).
FROM python:3.12-slim
WORKDIR /app
COPY tutorial14/controller/controller_service.py tutorial14/controller/thermostat_core.js tutorial14/controller/vectors.json ./
ENV TWIN_URL=http://twin:5010 CONTROLLER_BACKEND=cdl CONTROLLER_COMPOSE=1 PYTHONUNBUFFERED=1
USER nobody
CMD ["python", "controller_service.py", "--run"]
