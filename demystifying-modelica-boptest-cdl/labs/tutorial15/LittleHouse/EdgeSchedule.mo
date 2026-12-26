within LittleHouse;
partial model EdgeSchedule "External CDL edge schedule (Boolean heat/cool every 600 s)."
  Modelica.Blocks.Interfaces.BooleanOutput uHeat;
  Modelica.Blocks.Interfaces.BooleanOutput uCool;
end EdgeSchedule;