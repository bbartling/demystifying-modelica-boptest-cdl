within LittleHouse;
model Stage06_DetailedFreeFloat
  "Detailed plant with HVAC / edge calls disabled (free float)."
  Stage06_DetailedBuildings plant;
  Modelica.Blocks.Sources.BooleanConstant uHeatFalse(k=false);
  Modelica.Blocks.Sources.BooleanConstant uCoolFalse(k=false);

equation
  connect(uHeatFalse.y, plant.uHeat);
  connect(uCoolFalse.y, plant.uCool);
  annotation(experiment(StopTime=Data.compareStop_s, Interval=600));
end Stage06_DetailedFreeFloat;