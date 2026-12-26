within LittleHouse;
model Stage06_DetailedFreeFloat
  "Three-day January free float: no HVAC and no internal gains."
  Stage06_Plant plant(enableInternalGains=false, enableHvac=false);
  Modelica.Blocks.Sources.BooleanConstant uHeatOff(k=false);
  Modelica.Blocks.Sources.BooleanConstant uCoolOff(k=false);
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor = plant.TRoomSensor;
equation
  connect(uHeatOff.y, plant.uHeat);
  connect(uCoolOff.y, plant.uCool);
  annotation(experiment(StopTime=Data.compareStop_s, Interval=3600, Tolerance=1e-5));
end Stage06_DetailedFreeFloat;