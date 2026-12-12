model HouseClosedLoop
  "Closed loop: the CDL thermostat switching the house heater, with the house as 1R1C"
  parameter Real UA(unit="W/K") = HouseData.UA "House envelope conductance (Lesson 02)";
  parameter Real C(unit="J/K") = HouseData.C "House thermal capacitance (Lesson 02)";
  parameter Real QHeater(unit="W") = HouseData.QHeater "Heater sized from the design load";
  parameter Real TOutC = 0 "Constant outdoor temperature, C";
  parameter Real TStartC = 18 "Room temperature when the run starts, C";
  HeatingThermostat ctl;
  Buildings.Controls.OBC.CDL.Reals.Sources.Constant setpoint(
    k=Modelica.Units.Conversions.from_degC(HouseData.TSetC))
    "House heating setpoint";
  Real TRoomC(start=TStartC, fixed=true);
  Real QHeat(unit="W");
  Real EHeat(unit="J", start=0, fixed=true) "Heat delivered so far";
  Boolean heating;
equation
  connect(setpoint.y, ctl.TSet);
  ctl.TRoom = Modelica.Units.Conversions.from_degC(TRoomC);
  heating = ctl.heating;
  QHeat = if heating then QHeater else 0;
  C*der(TRoomC) = UA*(TOutC - TRoomC) + QHeat;
  der(EHeat) = QHeat;
end HouseClosedLoop;
