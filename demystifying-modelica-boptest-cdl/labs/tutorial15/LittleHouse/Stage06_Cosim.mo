within LittleHouse;
model Stage06_Cosim
  "Detailed plant for external CDL: Boolean heat/cool commands, facility electricity meter."
  Stage06_Plant plant;
  Modelica.Blocks.Interfaces.BooleanInput uHeat;
  Modelica.Blocks.Interfaces.BooleanInput uCool;
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor = plant.TRoomSensor;
  Modelica.Blocks.Interfaces.RealOutput PeleFacility = plant.PeleFacility;
  Modelica.Blocks.Interfaces.RealOutput QHvac = plant.QHvac;
equation
  connect(uHeat, plant.uHeat);
  connect(uCool, plant.uCool);
  annotation(experiment(StopTime=Data.compareStop_s, Interval=600, Tolerance=1e-5));
end Stage06_Cosim;