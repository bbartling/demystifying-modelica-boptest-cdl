# EnergyPlus twin service: API, house model, and /viewer/. Build from repository root (see docker-compose.yml).
FROM node:22-slim AS viewer
WORKDIR /build/viewer
COPY energyplus-twin/viewer/package.json energyplus-twin/viewer/package-lock.json ./
RUN npm ci
COPY demystifying-modelica-boptest-cdl/labs/tutorial05/webgl/StreamingAssets /course/StreamingAssets
ENV STREAMING_ASSETS_SRC=/course/StreamingAssets
COPY energyplus-twin/viewer ./
COPY energyplus-twin/examples/two_zone/sample_day.json /build/examples/two_zone/sample_day.json
COPY energyplus-twin/data/calibration_policy.json /build/data/calibration_policy.json
COPY energyplus-twin/controller/thermostat_core.js energyplus-twin/controller/thermostat_core.d.ts /build/controller/
COPY energyplus-twin/edge/sequence_core.js energyplus-twin/edge/sequence_core.d.ts energyplus-twin/edge/fake_outputs.js energyplus-twin/edge/fake_outputs.d.ts energyplus-twin/edge/units.js energyplus-twin/edge/units.d.ts /build/edge/
RUN npm run build

FROM python:3.12-slim AS energyplus
ARG EP_URL=https://github.com/NREL/EnergyPlus/releases/download/v26.1.0/EnergyPlus-26.1.0-6f2e40d102-Linux-Ubuntu24.04-x86_64.tar.gz
ARG EP_SHA256=b651f4197bfc147a0f66dc92c58895d1748bdadb7a0288145fa9d50375edfbca
RUN python - <<'PY'
import hashlib, os, tarfile, urllib.request
urllib.request.urlretrieve(os.environ["EP_URL"], "/tmp/ep.tgz")
got = hashlib.sha256(open("/tmp/ep.tgz", "rb").read()).hexdigest()
assert got == os.environ["EP_SHA256"], f"EnergyPlus download has SHA-256 {got}"
keep = ("pyenergyplus/", "libenergyplusapi.so", "libpython3.12.so", "Energy+.idd", "Energy+.schema.epJSON", "LICENSE.txt", "PythonLicense.txt",
        "WeatherData/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw")
# The converters for models of older versions, with the input definitions and names that they read.
tools = ("PreProcess/IDFVersionUpdater/Transition-V", "PreProcess/IDFVersionUpdater/V", "PreProcess/IDFVersionUpdater/Report Variables")
with tarfile.open("/tmp/ep.tgz") as tar:
    for m in tar:
        m.name = m.name.removeprefix("./").partition("/")[2]
        if m.name.startswith(keep + tools):
            tar.extract(m, "/opt/energyplus", filter="tar")
PY

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libx11-6 && rm -rf /var/lib/apt/lists/*
COPY --from=energyplus /opt/energyplus /opt/energyplus
WORKDIR /app/energyplus-twin
COPY energyplus-twin/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY energyplus-twin/adapter_contract.py ./
COPY energyplus-twin/data ./data
COPY energyplus-twin/model ./model
COPY energyplus-twin/twin_server ./twin_server
COPY energyplus-twin/controller/controller_service.py ./controller/
COPY --from=viewer /build/viewer/dist ./viewer/dist
RUN useradd --create-home twin && mkdir /data && chown twin /data
# Program files, the scored model and its score stay read-only for the server; edits go to the volume.
USER twin
ENV ENERGYPLUS_DIR=/opt/energyplus TWIN_DB=/data/twin.db TWIN_MODEL_DB=/data/models.db TWIN_VIEWER_DIR=/app/energyplus-twin/viewer/dist PYTHONUNBUFFERED=1
EXPOSE 5010
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD ["python", "-c", "import json,urllib.request as u; assert json.load(u.urlopen('http://127.0.0.1:5010/health', timeout=4))['ok']"]
# After 3 s an open request no longer delays the end, so simulations stop and runs are stored before Docker loses patience.
CMD ["python", "-m", "uvicorn", "twin_server.api:app", "--host", "0.0.0.0", "--port", "5010", "--no-access-log", "--timeout-graceful-shutdown", "3"]
