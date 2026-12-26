within LittleHouse;
model Stage05_IdealHVAC
  "Stage 5: ideal heat/cool limits driven by edge Boolean commands."
  Real TRoom(start=293.15, fixed=true);
  Real TWall(start=293.15, fixed=true);
  Modelica.Blocks.Interfaces.BooleanInput uHeat;
  Modelica.Blocks.Interfaces.BooleanInput uCool;
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor(final unit="K");
protected
  Real TOut;
  Real gOut = Data.uaEnvelope_WK / 2;
  Real gIn = Data.uaEnvelope_WK / 2;
  Real qHvac;
  Real qNetZone;
equation
  TOut = Data.toutTable[min(max(1, integer(time / 3600) + 1), Data.toutHours), 2];
  der(TWall) = (gOut * (TOut - TWall) + gIn * (TRoom - TWall)) / Data.cWall_JK;
  qHvac = Data.qHvacMax_W * (if uHeat then 1 else 0) - Data.qHvacMax_W * (if uCool then 1 else 0);
  qNetZone = gIn * (TWall - TRoom) + Data.uaInfiltration_WK * (TOut - TRoom) + Data.internalGain_W + qHvac;
  der(TRoom) = qNetZone / Data.cAir_JK;
  TRoomSensor = TRoom;
  annotation (experiment(StopTime=Data.compareStop_s, Interval=600));
end Stage05_IdealHVAC;
