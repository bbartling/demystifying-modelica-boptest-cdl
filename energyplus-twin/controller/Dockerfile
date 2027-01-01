# Shared controller, CDL backend: standard-library Python only. Build context is repository root.
FROM python:3.12-slim
WORKDIR /app
COPY energyplus-twin/controller/controller_service.py energyplus-twin/controller/thermostat_core.js energyplus-twin/controller/heating_thermostat.cdl.js energyplus-twin/controller/vectors.json ./
ENV TWIN_URL=http://twin:5010 CONTROLLER_BACKEND=cdl CONTROLLER_COMPOSE=1 PYTHONUNBUFFERED=1
USER nobody
CMD ["python", "controller_service.py", "--run"]