# Demystifying Modelica, BOPTEST, and CDL for HVAC Controls

A dirt-simple, hands-on set of labs for HVAC controls people who keep hearing
about **Modelica**, **BOPTEST**, and **CDL** and want to know what they actually
are, how they fit together, and how to run something small themselves.

No Buildings Library, no special license, nothing to buy. Just OpenModelica,
Python, and (for one step) EnergyPlus.

## The three names, in plain language

| Name | What it is | Think of it as |
| --- | --- | --- |
| **Modelica** | An open, equation-based modeling language. You write the physics as equations (energy balances, heat transfer, fluid flow) and a tool like OpenModelica figures out how to solve them over time. | The *simulation language* used to describe buildings, plants, and controllers. |
| **BOPTEST** (Building Optimization Testing Framework) | A set of ready-made Modelica building models packaged as FMUs, with a simple web API (REST/HTTP) that lets you read sensors and write setpoints and actuator commands. It gives everyone the same buildings and the same scoring, so control ideas can be compared fairly. | A *practice building and test bench* for trying out control strategies. |
| **CDL** (Control Description Language, ANSI/ASHRAE Standard 231) | A standard, vendor-neutral way to write HVAC control sequences as block diagrams (for example the ASHRAE Guideline 36 sequences). CDL is defined as a subset of Modelica, so a CDL sequence can be simulated, tested, and handed to a controls vendor without being tied to one product. | The *blueprint for the control sequence* itself. |

### How they relate

```
          Modelica  (the modeling language underneath)
          /                                      \
   BOPTEST                                   CDL (ASHRAE 231)
   building + plant models                   control sequences
   exposed through a test API                written as blocks
          \                                      /
           close the loop: a CDL sequence controls a BOPTEST building
```

- Modelica is the common foundation. BOPTEST's buildings are Modelica models, and CDL is a restricted subset of Modelica.
- BOPTEST answers: *"How does my controller perform on a realistic building?"*
- CDL answers: *"How do I write down the control sequence so anyone can read, test, and implement it the same way?"*

## Labs

| Lab | Topic | Tools |
| --- | --- | --- |
| [Tutorial 01](labs/tutorial01/README.md) | Your first Modelica models: a single-zone room cooling down, heating up, and following a week of Chicago winter weather (EnergyPlus TMY3), then compared against EnergyPlus. Checks the simple models against an exact hand solution. | OpenModelica, Python, EnergyPlus (optional) |

There are no BOPTEST or CDL labs in this repo yet. This first lab builds the
Modelica basics they both rely on.

## Prerequisites

- **OpenModelica** (developed and run with 1.26.3). Install from <https://openmodelica.org>. Make sure `omc` is on your PATH.
- **Python 3.10+** with the packages in `requirements.txt`:

  ```bash
  pip install -r requirements.txt
  ```

- **EnergyPlus** (optional, only for the EnergyPlus comparison step in Tutorial 01; developed with 26.1.0). Install from <https://energyplus.net>. If it is not in a default location, set the `ENERGYPLUS_DIR` environment variable to its install folder.
- **BOPTEST** (not needed for Tutorial 01) runs in Docker. See <https://github.com/ibpsa/project1-boptest>.

## Repository layout

```
.
├── README.md            this file
├── LICENSE              MIT
├── requirements.txt     Python packages for the plotting/validation scripts
└── labs/
    └── tutorial01/      first Modelica room models + EnergyPlus comparison
```

Files that OpenModelica and EnergyPlus generate when you build or simulate
(compiled C code, executables, `*_res.csv` results, logs, EnergyPlus output
folders, plots) are listed in `.gitignore` and are not committed. Each lab
README shows how to regenerate them.

## License

[MIT](LICENSE)
