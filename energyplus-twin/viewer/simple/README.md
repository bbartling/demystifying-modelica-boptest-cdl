# Office and site

Two small apps for a twin server. Everything else stays in the full viewer, behind **Advanced**.

| | Office, port 5200 | Site, port 5300 |
| --- | --- | --- |
| Question | What is the building made of, and does the model match the bills? | How is it running? |
| Shows | Four lights: Model, Calibrate, Link, Live. Every room can be taken apart: layers, windows, glass share, heat transfer methods | The building in 3D and its system in one drawing. Drag any box |
| Data | The twin server | A building package, and readings once it is linked |

1. **Model.** Click a room. A method marked *This room* is set in its `Zone` object, all others hold for the whole building. R-values are those of the layers, without air films.
2. **Calibrate.** Twelve months of electricity against the bills, with the NMBE and CV(RMSE) limits of ASHRAE Guideline 14 (p = 1). Gas is not compared here.
3. **Link.** Download the building package and load it in the site app. `"practice": true` offers a practice link with made readings, and it is called practice wherever it shows.
4. **Live.** Sensor against EnergyPlus alone. More than 1.1 °C (2 °F) apart on average asks for a new calibration. This limit is ours and not part of Guideline 14.

A package contains the shape and names of all rooms. Treat it like the model file.

~~~powershell
npm run build:simple
docker build -t simple-ui -f simple/Dockerfile .
~~~

[`serve.py`](serve.py) says how to name the twin servers. It has no sign-in: publish its ports on `127.0.0.1` only.
