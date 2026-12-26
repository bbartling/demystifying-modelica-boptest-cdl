within LittleHouse;
model Stage06_ModelicaOnly
  "Detailed Buildings plant with CDL thermostat (Modelica-only finale, no EnergyPlus)."
  HeatingThermostat ctl;
  Stage06_DetailedBuildings plant;
  Modelica.Blocks.Sources.Constant tHeat(k=Data.THeatSet);
  Modelica.Blocks.Sources.Constant tCool(k=Data.TCoolSet);

equation
  connect(tHeat.y, ctl.TSetHeat);
  connect(tCool.y, ctl.TSetCool);
  connect(plant.TRoomSensor, ctl.TRoom);
  connect(ctl.heating, plant.uHeat);
  connect(ctl.cooling, plant.uCool);
  annotation(experiment(StopTime=Data.compareStop_s, Interval=600));
end Stage06_ModelicaOnly;