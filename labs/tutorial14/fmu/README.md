# Controller FMU

`docker compose --profile fmu up --build` mounts this folder read-only at `/fmu`. Put the compiled controller here as
`controller.fmu`: an FMI 2.0 co-simulation FMU with inputs `TSetHeat`, `TSetCool` and `TRoom` in kelvin and Boolean
outputs `heating` and `cooling`, such as the Lesson 2 thermostat from `python labs/tutorial02/export_fmu.py`
(`labs/tutorial02/build/HeatingThermostat.fmu`).

FMU files are build results and are not kept in the repository.
