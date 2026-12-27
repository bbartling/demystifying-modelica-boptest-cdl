within LittleHouse;
model Stage06_EdgeFMU
  "FMI 2.0 co-simulation plant: single hvacMode input (0=off, 1=heat, 2=cool)."
  parameter Modelica.Units.SI.Temperature TAir_start = Data.freefloatInitial_K;
  Stage06_Plant plant(TAir_start = TAir_start);
  Modelica.Blocks.Interfaces.IntegerInput hvacMode(min = 0, max = 2, start = 0);
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor = plant.TRoomSensor;
  Modelica.Blocks.Interfaces.RealOutput QHvac = plant.QHvac;
  Modelica.Blocks.Interfaces.RealOutput PeleFacility = plant.PeleFacility;
equation
  plant.uHeat = hvacMode == 1;
  plant.uCool = hvacMode == 2;
  annotation(
    experiment(StopTime = 259200, Interval = 600, Tolerance = 1e-5),
    Documentation(info = "<html><p>Edge CDL: set <code>hvacMode</code> each communication step (0 off, 1 heat, 2 cool).</p></html>"));
end Stage06_EdgeFMU;