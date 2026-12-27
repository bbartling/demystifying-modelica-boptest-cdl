within LittleHouse;
model Stage06_EdgeFMU
  "FMI 2.0 co-simulation plant: modulating heat/cool fractions (0-1)."
  parameter Modelica.Units.SI.Temperature TAir_start = Data.freefloatInitial_K;
  Stage06_Plant plant(modulatingHvac=true, TAir_start=TAir_start);
  Modelica.Blocks.Interfaces.RealInput uHeatFrac(min=0, max=1, start=0);
  Modelica.Blocks.Interfaces.RealInput uCoolFrac(min=0, max=1, start=0);
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor = plant.TRoomSensor;
  Modelica.Blocks.Interfaces.RealOutput QHvac = plant.QHvac;
  Modelica.Blocks.Interfaces.RealOutput PeleFacility = plant.PeleFacility;
  Modelica.Blocks.Sources.BooleanConstant heatOff(k=false);
  Modelica.Blocks.Sources.BooleanConstant coolOff(k=false);
equation
  connect(uHeatFrac, plant.uHeatFrac);
  connect(uCoolFrac, plant.uCoolFrac);
  connect(heatOff.y, plant.uHeat);
  connect(coolOff.y, plant.uCool);
  annotation(
    experiment(StopTime=259200, Interval=600, Tolerance=1e-5),
    Documentation(info = "<html><p>Edge CDL: set <code>uHeatFrac</code> / <code>uCoolFrac</code> each communication step.</p></html>"));
end Stage06_EdgeFMU;