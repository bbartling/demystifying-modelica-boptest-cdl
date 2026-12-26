block HeatingThermostat
  "Zone heat/cool thermostat from CDL elementary blocks (heat call + cool call)"
  Buildings.Controls.OBC.CDL.Interfaces.RealInput TSetHeat(
    final quantity="ThermodynamicTemperature", final unit="K", displayUnit="degC")
    "Heating setpoint";
  Buildings.Controls.OBC.CDL.Interfaces.RealInput TSetCool(
    final quantity="ThermodynamicTemperature", final unit="K", displayUnit="degC")
    "Cooling setpoint";
  Buildings.Controls.OBC.CDL.Interfaces.RealInput TRoom(
    final quantity="ThermodynamicTemperature", final unit="K", displayUnit="degC")
    "Measured room air temperature";
  Buildings.Controls.OBC.CDL.Interfaces.BooleanOutput heating
    "True when heating equipment should run";
  Buildings.Controls.OBC.CDL.Interfaces.BooleanOutput cooling
    "True when cooling equipment should run";

  Buildings.Controls.OBC.CDL.Reals.Subtract errHea
    "error = TSetHeat - TRoom";
  Buildings.Controls.OBC.CDL.Reals.Hysteresis hysHea(
    uLow=-0.5, uHigh=0.5, pre_y_start=false)
    "Heating call: ON above +0.5 K error, OFF below -0.5 K";

  Buildings.Controls.OBC.CDL.Reals.Subtract errCoo
    "error = TRoom - TSetCool";
  Buildings.Controls.OBC.CDL.Reals.Hysteresis hysCoo(
    uLow=-0.5, uHigh=0.5, pre_y_start=false)
    "Cooling call: ON above +0.5 K error, OFF below -0.5 K";
equation
  connect(TSetHeat, errHea.u1);
  connect(TRoom, errHea.u2);
  connect(errHea.y, hysHea.u);
  connect(hysHea.y, heating);

  connect(TRoom, errCoo.u1);
  connect(TSetCool, errCoo.u2);
  connect(errCoo.y, hysCoo.u);
  connect(hysCoo.y, cooling);
end HeatingThermostat;
