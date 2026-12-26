within LittleHouse;
model Stage06_ModelicaOnly
  "Annual Chicago weather: CDL HeatingThermostat inside the model (in-plant controller; contrast with Stage06_ExternalSchedule at the IoT edge)."
  HeatingThermostat ctl;
  Stage06_Plant plant;
  Modelica.Blocks.Sources.Constant tHeat(k=Data.THeatSet);
  Modelica.Blocks.Sources.Constant tCool(k=Data.TCoolSet);
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor = plant.TRoomSensor;
  Modelica.Blocks.Interfaces.RealOutput PeleFacility = plant.PeleFacility;
equation
  connect(tHeat.y, ctl.TSetHeat);
  connect(tCool.y, ctl.TSetCool);
  connect(plant.TRoomSensor, ctl.TRoom);
  connect(ctl.heating, plant.uHeat);
  connect(ctl.cooling, plant.uCool);
  annotation(
    experiment(StopTime=Data.annualStop_s, Interval=21600, Tolerance=1e-5));
end Stage06_ModelicaOnly;