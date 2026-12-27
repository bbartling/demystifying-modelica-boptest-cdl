within LittleHouse;
model Stage06_ExternalSchedule
  "Replay edge uHeat/uCool schedule (from Python CDL) on the detailed plant."
  EdgeScheduleImpl sched;
  Stage06_Plant plant;
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor = plant.TRoomSensor;
  Modelica.Blocks.Interfaces.RealOutput PeleFacility = plant.PeleFacility;
  Modelica.Blocks.Interfaces.RealOutput QHvac = plant.QHvac;
  Modelica.Blocks.Interfaces.RealOutput QInf = plant.QInf;
  Modelica.Blocks.Interfaces.RealOutput uHeatEcho = if plant.uHeat then 1.0 else 0.0;
  Modelica.Blocks.Interfaces.RealOutput uCoolEcho = if plant.uCool then 1.0 else 0.0;
  Modelica.Blocks.Interfaces.RealOutput QHvacEcho = plant.QHvac;
equation
  connect(sched.uHeat, plant.uHeat);
  connect(sched.uCool, plant.uCool);
  annotation(
    experiment(StopTime=Data.compareStop_s, Interval=600, Tolerance=1e-5));
end Stage06_ExternalSchedule;