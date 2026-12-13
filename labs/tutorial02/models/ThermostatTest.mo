model ThermostatTest
  "Open-loop check: scripted room temperatures around heat and cool setpoints"
  HeatingThermostat ctl;
  parameter Real TSetHeat = HouseData.TSetHeatC "House heating setpoint, C";
  parameter Real TSetCool = HouseData.TSetCoolC "House cooling setpoint, C";
  Real TRoom;
  Boolean heating;
  Boolean cooling;
equation
  // 0-540 s: heating staircase around TSetHeat (same offsets as before).
  // 540-1080 s: cooling staircase around TSetCool.
  TRoom = if time < 540 then
    TSetHeat + (if time < 60 then 0 else if time < 120 then -1
      else if time < 180 then 0 else if time < 240 then 1
      else if time < 300 then 0 else if time < 360 then -0.5
      else if time < 420 then -1 else if time < 480 then 0.5
      else 1)
  else
    TSetCool + (if time < 600 then 0 else if time < 660 then 1
      else if time < 720 then 0 else if time < 780 then -1
      else if time < 840 then 0 else if time < 900 then 0.5
      else if time < 960 then 1 else if time < 1020 then -0.5
      else -1);
  ctl.TSetHeat = Modelica.Units.Conversions.from_degC(TSetHeat);
  ctl.TSetCool = Modelica.Units.Conversions.from_degC(TSetCool);
  ctl.TRoom = Modelica.Units.Conversions.from_degC(TRoom);
  heating = ctl.heating;
  cooling = ctl.cooling;
end ThermostatTest;
