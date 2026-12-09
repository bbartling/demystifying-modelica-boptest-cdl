block HeatingThermostat
  Buildings.Controls.OBC.CDL.Interfaces.RealInput TSet;
  Buildings.Controls.OBC.CDL.Interfaces.RealInput TRoom;
  Buildings.Controls.OBC.CDL.Interfaces.BooleanOutput heating;
  Buildings.Controls.OBC.CDL.Reals.Subtract err;
  Buildings.Controls.OBC.CDL.Reals.Hysteresis hys(
    uLow=-0.5, uHigh=0.5, pre_y_start=false);
equation
  connect(TSet, err.u1);
  connect(TRoom, err.u2);
  connect(err.y, hys.u);
  connect(hys.y, heating);
end HeatingThermostat;
