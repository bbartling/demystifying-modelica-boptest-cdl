# Twin server: EnergyPlus 26.1, the Lesson 0 house, HTTP API and web page. Build from labs/ (see docker-compose.yml).
FROM node:22-slim AS viewer
WORKDIR /labs/twin_viewer
COPY twin_viewer/package.json twin_viewer/package-lock.json ./
RUN npm ci
COPY tutorial05/webgl/StreamingAssets /labs/tutorial05/webgl/StreamingAssets
COPY twin_viewer ./
RUN npm run build

FROM python:3.12-slim AS energyplus
ARG EP_URL=https://github.com/NREL/EnergyPlus/releases/download/v26.1.0/EnergyPlus-26.1.0-6f2e40d102-Linux-Ubuntu24.04-x86_64.tar.gz
ARG EP_SHA256=b651f4197bfc147a0f66dc92c58895d1748bdadb7a0288145fa9d50375edfbca
# Keep only what the Python API needs: about 85 MB of 880 MB.
RUN python - <<'PY'
import hashlib, os, tarfile, urllib.request
urllib.request.urlretrieve(os.environ["EP_URL"], "/tmp/ep.tgz")
got = hashlib.sha256(open("/tmp/ep.tgz", "rb").read()).hexdigest()
assert got == os.environ["EP_SHA256"], f"EnergyPlus download has SHA-256 {got}"
keep = ("pyenergyplus/", "libenergyplusapi.so", "libpython3.12.so", "Energy+.idd", "LICENSE.txt", "PythonLicense.txt",
        "WeatherData/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw")
with tarfile.open("/tmp/ep.tgz") as tar:
    for m in tar:
        m.name = m.name.removeprefix("./").partition("/")[2]
        if m.name.startswith(keep):
            tar.extract(m, "/opt/energyplus", filter="tar")
PY

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libx11-6 && rm -rf /var/lib/apt/lists/*
COPY --from=energyplus /opt/energyplus /opt/energyplus
WORKDIR /app/labs/tutorial14
COPY tutorial14/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY tutorial14/adapter_contract.py ./
COPY tutorial14/data ./data
# The one and only IDF of the server.
COPY tutorial14/model ./model
COPY tutorial14/twin_server ./twin_server
# cdl_python applies the shared CDL in-process (cdl_control imports controller_service).
COPY tutorial14/controller/controller_service.py ./controller/
COPY --from=viewer /labs/twin_viewer/dist /app/labs/twin_viewer/dist
RUN useradd --create-home twin && mkdir /data && chown twin /data
USER twin
ENV ENERGYPLUS_DIR=/opt/energyplus TWIN_DB=/data/twin.db PYTHONUNBUFFERED=1
EXPOSE 5010
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD ["python", "-c", "import json,urllib.request as u; assert json.load(u.urlopen('http://127.0.0.1:5010/health', timeout=4))['ok']"]
CMD ["python", "-m", "uvicorn", "twin_server.api:app", "--host", "0.0.0.0", "--port", "5010", "--no-access-log"]
