# Lesson 13 · Upstream Alfalfa: what it does well and its hard limitations

[Course home](../../README.md) | [Previous: Lesson 12](../tutorial12/README.md) | [Next: Lesson 14](../tutorial14/README.md)

This lesson is a reading lesson. It records what [upstream Alfalfa](https://github.com/NatLabRockies/alfalfa) does well and where it stops, based on a source review and one live local run on 2026-12-23. It has no runner. [Lesson 14](../tutorial14/README.md) is the hands-on twin you can run after Lesson 8.

## What was checked

| Item | Value |
| --- | --- |
| Repository | [`NatLabRockies/alfalfa`](https://github.com/NatLabRockies/alfalfa), default branch `develop` at `6c76e0b` (2026-10-29) |
| Latest release | `v1.0.0` (`47284f7`, published 2025-09-30). `develop` is 19 commits ahead, mostly dependency bumps |
| Images | `ghcr.io/natlabrockies/alfalfa/{web,worker}`. `:latest` is the 2025-09-30 release build; `:develop` is the 2026-10-29 build |
| Hosting | Self-hosted only: Docker Compose, Swarm or Kubernetes. The wiki lists hosted instances only for internal NREL users |
| Engines in the worker | EnergyPlus 24.2.0, OpenStudio 3.9.0, PyFMI 2.14.0 |
| Live run | `develop` images, local Docker Compose, one OpenStudio small-office workflow and the bundled `wrapped.fmu` |

## What Alfalfa does well

- **Custom buildings.** Unlike BOPTEST's fixed catalog, you upload your own model. An OpenStudio workflow folder (`workflow.osw`, seed `.osm`, `.epw`) zipped up, or an `.fmu`. The small-office upload preprocessed in about 4 seconds and ran.
- **Step-by-step control.** `externalClock: true` makes the run wait for `POST /api/v2/runs/{id}/advance`. Each step is one model minute.
- **Overrides that can be released.** In the live run, writing `21.0` to the heating setpoint schedule `OfficeSmall HTGSETP_SCH_NO_OPTIMUM` changed its read-back from `15.56` to `21`. Writing `null` released it, and it read `15.56` again. Stop and `DELETE /runs/{id}` (204) worked.
- **A shared API shape.** Its OpenAPI file is titled "Alfalfa-BOPTEST Unified Virtual Building Control API". Runs, points and values follow the same pattern as BOPTEST.
- **No AWS account.** The "S3" storage is a MinIO container inside the Compose stack (`S3_URL=http://minio:9000`, bucket `alfalfa`). It holds uploaded models and finished run archives.

## Hard limitations

| Limitation | Detail |
| --- | --- |
| No Postgres backend | `alfalfa_worker/lib/alfalfa_connections_manager.py` connects to MongoDB, Redis and S3/MinIO, plus InfluxDB when the optional historian is on. Postgres appears nowhere in the source |
| Cost of adding Postgres | A Postgres store would mean a fork that replaces MongoDB and Redis for run state and point values, plus an upstream PR. That is a large change to a stack we would not own |
| Dead MinIO tags in `v1.0.0` | The `v1.0.0` Compose file pulls `minio/minio` and `minio/mc` from Docker Hub. Upstream [#662](https://github.com/NatLabRockies/alfalfa/pull/662) says Docker Hub no longer serves them. `develop` builds its own MinIO and mc images and publishes them on GHCR |
| Bucket setup can fail silently | The `mc` init script does not stop on error. In the live run it failed once, still printed "Bucket created successfully", and left no bucket, so uploads returned 404 until the bucket was created by hand |
| Client uploads straight to storage | `POST /api/v2/models/upload` returns a presigned POST aimed at `S3_URL_EXTERNAL` (default `http://localhost:9000`). The client machine must be able to reach that address, so it has to change if the MinIO port is remapped |
| No bare `.idf` | EnergyPlus models must be packaged as an OpenStudio workflow. Points are exposed through OpenStudio measures |
| Fixed step | Every step is 1 model minute |
| Models cannot be deleted by API | There is `DELETE /runs/{id}` but no endpoint to delete a model |
| Client rename | `alfalfa-client` (1.0.0 on PyPI) is being renamed to `pacer-client`; `AlfalfaClient` is now an alias of `PacerClient` |
| Stack size | Five or six services. Images: worker 2.17 GB, web 698 MB, MongoDB 874 MB, Redis 117 MB, MinIO 110 MB |

## Live FMU bug

The bundled `wrapped.fmu` (FMI 2.0 co-simulation) uploaded, reached READY and RUNNING, and advanced on the external clock. **Every output read back as `null`**, from both the client and the raw `GET /runs/{id}/points/values`.

The cause is in [`alfalfa_worker/jobs/modelica/step_run.py`, line 103](https://github.com/NatLabRockies/alfalfa/blob/6c76e0b04fccc1fcbf64f8304bf622bc26710368/alfalfa_worker/jobs/modelica/step_run.py#L103):

~~~python
value = y_output[point.name]
point.value = y_output
~~~

The second line stores the whole output dictionary instead of `value`. Redis held `n:{'time': ..., ...}` for each output point, which the API returns as `null`. The line dates from commit `33cc2b2` (2022-12-05) and is also in `v1.0.0`.

Related open upstream issues: [#323](https://github.com/NatLabRockies/alfalfa/issues/323) "Make Alfalfa work again w/Spawn", [#253](https://github.com/NatLabRockies/alfalfa/issues/253) Spawn test, [#159](https://github.com/NatLabRockies/alfalfa/issues/159) Spawn model setup docs (the wiki page is still "TODO"), and [#648](https://github.com/NatLabRockies/alfalfa/issues/648) running an FMU exported from OpenModelica.

So the path we care most about, a custom Modelica or CDL FMU driving a unique building, did not return readable outputs in this run.

## Bottom line

Alfalfa proves the idea: upload any building, step it on an external clock, override a point and release it. But it stores data in MongoDB, Redis and MinIO, not Postgres. Its FMU outputs were unreadable in the live run, and Spawn support has open issues. Adding Postgres would mean forking and maintaining someone else's multi-service stack.

We keep the ideas and drop the stack. [Lesson 14](../tutorial14/README.md) walks through the shipping **energyplus-twin** Docker service (HTTP API, external control, agent IDF workspace). The same app's README also documents the longer-term Postgres worker design behind `schema.sql`.
