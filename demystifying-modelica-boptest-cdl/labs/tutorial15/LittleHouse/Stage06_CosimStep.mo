within LittleHouse;
model Stage06_CosimStep
  "One 600 s CDL step with constant heat/cool commands (closed-loop driver in Python)."
  parameter Real uHeatCmd = 0 "1 for heating on (overridable from Python).";
  parameter Real uCoolCmd = 0 "1 for cooling on (overridable from Python).";
  parameter Modelica.Units.SI.Temperature TAir_start = 293.15;
  Stage06_Plant plant(TAir_start=TAir_start);
  Modelica.Blocks.Sources.BooleanConstant heatConst(k=uHeatCmd >= 0.5);
  Modelica.Blocks.Sources.BooleanConstant coolConst(k=uCoolCmd >= 0.5);
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor = plant.TRoomSensor;
  Modelica.Blocks.Interfaces.RealOutput PeleFacility = plant.PeleFacility;
  Modelica.Blocks.Interfaces.RealOutput QHvac = plant.QHvac;
equation
  connect(heatConst.y, plant.uHeat);
  connect(coolConst.y, plant.uCool);
  annotation(experiment(StopTime=600, Interval=1, Tolerance=1e-5));
end Stage06_CosimStep;