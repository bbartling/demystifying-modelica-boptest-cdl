within LittleHouse;
model Stage05_CDLStandalone
  "CDL thermostat at the edge driving stage 5 (standalone OpenModelica check)."
  HeatingThermostat ctl;
  Stage05_IdealHVAC plant;
  Modelica.Blocks.Sources.Constant tHeat(k=Data.THeatSet);
  Modelica.Blocks.Sources.Constant tCool(k=Data.TCoolSet);

equation
  connect(tHeat.y, ctl.TSetHeat);
  connect(tCool.y, ctl.TSetCool);
  connect(plant.TRoomSensor, ctl.TRoom);
  connect(ctl.heating, plant.uHeat);
  connect(ctl.cooling, plant.uCool);
  annotation (experiment(StopTime=Data.compareStop_s, Interval=600));
end Stage05_CDLStandalone;