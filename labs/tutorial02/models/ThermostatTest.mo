model ThermostatTest
  "Deadband bench test: scripted zone temperatures through heat and cool hysteresis"
  HeatingThermostat ctl;
  parameter Real TSetHeat = HouseData.TSetHeatC "House heating setpoint, C";
  parameter Real TSetCool = HouseData.TSetCoolC "House cooling setpoint, C";
  parameter Real d = ctl.hysHea.uHigh "Half-width shared by both calls, K";
  Real TRoom;
  Boolean heating;
  Boolean cooling;
equation
  // Scripted sensor values. Visit each threshold and cross it in both directions.
  TRoom = if time < 540 then
    TSetHeat + d * (if time < 60 then 0 else if time < 120 then -2
      else if time < 180 then 0 else if time < 240 then 2
      else if time < 300 then 0 else if time < 360 then -1
      else if time < 420 then -2 else if time < 480 then 1
      else 2)
  else
    TSetCool + d * (if time < 600 then 0 else if time < 660 then 2
      else if time < 720 then 0 else if time < 780 then -2
      else if time < 840 then 0 else if time < 900 then 1
      else if time < 960 then 2 else if time < 1020 then -1
      else -2);
  ctl.TSetHeat = Modelica.Units.Conversions.from_degC(TSetHeat);
  ctl.TSetCool = Modelica.Units.Conversions.from_degC(TSetCool);
  ctl.TRoom = Modelica.Units.Conversions.from_degC(TRoom);
  heating = ctl.heating;
  cooling = ctl.cooling;
end ThermostatTest;
