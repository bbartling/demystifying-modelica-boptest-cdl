# Optional EnergyPlus MCP review

The twin runs without MCP. This optional LBNL tool can inspect a disposable copy
of an IDF. It has editing and execution tools too, so use a separate workspace
and review every proposed change. The commands below are a manual recipe for
Windows PowerShell with Git and Docker running Linux containers. They do not
change an existing MCP configuration. The pinned upstream README and Dockerfile
were inspected. A local Docker test with LF shell scripts and the Linux
environment below initialized server 0.3.0, listed 19 tools and loaded the
public single-zone sample with six surfaces. Tool counts may vary by profile.

## Prepare an isolated copy

These commands fetch and build third-party software when **you** run them.
Review the upstream source and Dockerfile first. The build downloads dependencies
and EnergyPlus and can take significant disk space and time.

```powershell
$sha = 'ee32f2585966d8670b4a95014f631e0c6e0c50de'
$root = Join-Path ([IO.Path]::GetTempPath()) ("energyplus-mcp-" + [guid]::NewGuid())
$src = Join-Path $root 'source'
New-Item -ItemType Directory -Path $root | Out-Null
git clone -c core.autocrlf=false --no-checkout https://github.com/LBNL-ETA/EnergyPlus-MCP.git $src
if ($LASTEXITCODE -ne 0) { throw 'Clone failed' }
git -C $src checkout --detach $sha
if ($LASTEXITCODE -ne 0) { throw 'Checkout failed' }
$actual = git -C $src rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $actual -ne $sha) { throw 'Revision mismatch' }
docker build -t "energyplus-mcp-review:$sha" -f "$src/.devcontainer/Dockerfile" "$src/.devcontainer"
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
$image = docker image inspect --format '{{.Id}}' "energyplus-mcp-review:$sha"
if ($LASTEXITCODE -ne 0 -or -not $image) { throw 'Image lookup failed' }
```

Keep Linux shell scripts in LF format. Windows CRLF conversion broke the
transition installer during testing. The upstream development image contains
the engine and tools. The checkout is
mounted as the temporary working directory so the server can create its own
environment and work files. On Linux, the container's `vscode` user needs
write permission to this disposable checkout. Do not mount your repository,
home directory or proprietary building. The pinned Dockerfile defaults to
EnergyPlus 26.2.0. Its engine is separate from the twin's engine.

## Stdio configuration

Generate a configuration fragment for manual review. It uses the resolved image
ID and absolute temporary path. Add it only to an isolated client configuration
if you choose to connect it. The fragment does not edit your IDE or existing
servers. The server uses stdio, so do not allocate a TTY.

```powershell
$fragment = @{
  mcpServers = @{
    energyplus_review = @{
      command = 'docker'
      args = @('run','--rm','-i','-e','UV_PROJECT_ENVIRONMENT=/tmp/energyplus-venv',
        '--mount',"type=bind,source=$src,target=/workspace",
        '-w','/workspace/energyplus-mcp-server',$image.Trim(),
        'uv','run','--frozen','python','-m','energyplus_mcp_server.server')
    }
  }
}
$fragment | ConvertTo-Json -Depth 8
```

The JSON uses the Claude Desktop format. For Codex CLI the corresponding
section is `[mcp_servers.energyplus_review]` with `command` and `args` from
the fragment. The upstream README also describes the custom stdio dialog.
Check the client lists `model_preflight`, `simulation_manager` and the domain
managers. If startup fails, inspect Docker stderr and the pinned checkout's
lockfile and README. No host EnergyPlus installation is required for this route.

## Review physics on a copy

Start with the twin's [physics evidence and decision rules](PHYSICS.md).
Check the global heat balance method, surface overrides, material data, both
convection algorithms, room air model, zone air integration and timestep.
Where a tool lacks a setting, inspect the IDF and the matching engine schema.
Do not infer support from the tool name. Change one assumption per candidate.
For a 26.1 baseline, use the twin for the actual comparison unless the MCP
engine is also 26.1. A newer output IDF cannot be assumed to run on an older engine.

Start with upstream samples, or copy only an authorized, sanitized IDF and
weather file into the temporary checkout's `energyplus-mcp-server/work/models/uploads`
directory. Do not upload private models, schedules, credentials or site data
to an unapproved client or service. Verify referenced external files and
plugins before any simulation. Tool arguments below are examples for the
upstream sample files.

1. Use `model_preflight` with `action: load` and
   `idf_path: sample_files/basic/1ZoneUncontrolled.idf`. Check the model
   version and path. Use `model_preflight` with `action: readiness`,
   `idf_path: sample_files/basic/5ZoneAirCooled.idf` and
   `weather_file: sample_files/weather/USA_CA_San.Francisco.Intl.AP.724940_TMY3.epw`.
2. Inspect geometry, constructions, internal loads, schedules and HVAC
   connections. `hvac_loop_inspect` with `action: discover`,
   `idf_path: sample_files/basic/5ZoneAirCooled.idf` and `types: all` is
   available in the documented master surface. If the default domain profile
   lacks it, inspect the available `hvac_manager` tools instead. Check
   setpoints, sizing, units, weather and run periods against the baseline.
3. Run only a disposable copy using `simulation_manager` with `action: run`,
   its IDF path and the matching weather file. Review the EnergyPlus error
   file with `post_processing` and `action: parse_errors` using the returned
   `err_file_path`. Resolve severe and fatal errors before interpreting results.
4. For a proposed physics change, inspect the relevant domain manager's
   schema, preview a dry run where supported, and save changes to a new derived
   IDF. Compare geometry, envelope, schedules, controls, equipment and output
   units with the baseline. Rerun both under identical weather and settings.
   Compare zone temperatures, loads, energy totals and unmet hours. Record
   warnings and assumptions. A successful run alone does not validate physics.

Before using results in this project, compare the IDF `Version` and actual
engine version with the twin's pinned engine. If they differ, stop the
comparison. Use an explicitly reviewed matching build or a copy-only version
transition, then rerun and review the transition and results. Never silently
upgrade the canonical model or substitute MCP outputs for the twin's validated
baseline. Keep private results in approved storage and remove the temporary
checkout and image only after reviewing what needs retaining.

Upstream references

- [Pinned README](https://github.com/LBNL-ETA/EnergyPlus-MCP/blob/ee32f2585966d8670b4a95014f631e0c6e0c50de/README.md)
- [Pinned Dockerfile](https://github.com/LBNL-ETA/EnergyPlus-MCP/blob/ee32f2585966d8670b4a95014f631e0c6e0c50de/.devcontainer/Dockerfile)
