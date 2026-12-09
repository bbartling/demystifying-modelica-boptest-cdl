model ThermostatTest
  HeatingThermostat ctl;
  Real TSet = 21;
  Real TRoom;
  Boolean heating;
equation
  TRoom = if time < 60 then 21 else if time < 120 then 20
    else if time < 180 then 21 else if time < 240 then 22
    else if time < 300 then 21 else if time < 360 then 20.5
    else if time < 420 then 20 else if time < 480 then 21.5
    else 22;
  ctl.TSet = TSet;
  ctl.TRoom = TRoom;
  heating = ctl.heating;
end ThermostatTest;
