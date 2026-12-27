within LittleHouse;
model Stage06_EdgeIdle
  "Native OMC reference for HVAC-off edge FMU (hvacMode=0)."
  Stage06_EdgeFMU plant;
  Modelica.Blocks.Sources.IntegerConstant mode(k=0);
equation
  connect(mode.y, plant.hvacMode);
end Stage06_EdgeIdle;