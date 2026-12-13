model ThermostatTest
  "Open-loop check: feed the CDL thermostat a staircase of room temperatures around the house setpoint"
  HeatingThermostat ctl;
  parameter Real TSet = HouseData.TSetC "House heating setpoint, C";
  Real TRoom;
  Boolean heating;
equation
  TRoom = TSet + (if time < 60 then 0 else if time < 120 then -1
    else if time < 180 then 0 else if time < 240 then 1
    else if time < 300 then 0 else if time < 360 then -0.5
    else if time < 420 then -1 else if time < 480 then 0.5
    else 1);
  ctl.TSet = Modelica.Units.Conversions.from_degC(TSet);
  ctl.TRoom = Modelica.Units.Conversions.from_degC(TRoom);
  heating = ctl.heating;
end ThermostatTest;
