within LittleHouse;
model Stage06_CosimStep
  "One 600 s CDL step with constant heat/cool commands (closed-loop driver in Python)."
  parameter Real uHeatCmd = 0 "1 for heating on (Python -override each 600 s window).";
  parameter Real uCoolCmd = 0 "1 for cooling on (Python -override each 600 s window).";
  parameter Modelica.Units.SI.Temperature TAir_start = 293.15;
  Stage06_Plant plant(TAir_start=TAir_start);
  Modelica.Blocks.Sources.BooleanConstant heatConst(k=uHeatCmd >= 0.5);
  Modelica.Blocks.Sources.BooleanConstant coolConst(k=uCoolCmd >= 0.5);
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor = plant.TRoomSensor;
  Modelica.Blocks.Interfaces.RealOutput PeleFacility = plant.PeleFacility;
  Modelica.Blocks.Interfaces.RealOutput QHvac = plant.QHvac;
  Modelica.Blocks.Interfaces.RealOutput uHeatEcho = if plant.uHeat then 1.0 else 0.0;
  Modelica.Blocks.Interfaces.RealOutput uCoolEcho = if plant.uCool then 1.0 else 0.0;
equation
  connect(heatConst.y, plant.uHeat);
  connect(coolConst.y, plant.uCool);
  annotation(experiment(StopTime=600, Interval=1, Tolerance=1e-5));
end Stage06_CosimStep;