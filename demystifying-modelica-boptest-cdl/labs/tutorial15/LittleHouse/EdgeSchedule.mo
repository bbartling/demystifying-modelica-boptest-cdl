within LittleHouse;
partial model EdgeSchedule "External CDL edge schedule (Boolean heat/cool; step size from generated table)."
  Modelica.Blocks.Interfaces.BooleanOutput uHeat;
  Modelica.Blocks.Interfaces.BooleanOutput uCool;
end EdgeSchedule;