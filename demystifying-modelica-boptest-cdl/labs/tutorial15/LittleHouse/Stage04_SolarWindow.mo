within LittleHouse;
model Stage04_SolarWindow
  "Stage 4: internal gains plus transmitted solar (hourly average)."
  Real TRoom(start=293.15, fixed=true);
  Real TWall(start=293.15, fixed=true);
protected
  Real TOut;
  Real gOut = Data.uaEnvelope_WK / 2;
  Real gIn = Data.uaEnvelope_WK / 2;
  Real qNetZone;
equation
  TOut = Data.toutTable[min(max(1, integer(time / 3600) + 1), Data.toutHours), 2];
  der(TWall) = (gOut * (TOut - TWall) + gIn * (TRoom - TWall)) / Data.cWall_JK;
  qNetZone = gIn * (TWall - TRoom) + Data.uaInfiltration_WK * (TOut - TRoom)
    + Data.internalGain_W + Data.solarGain_W;
  der(TRoom) = qNetZone / Data.cAir_JK;
  annotation (experiment(StopTime=Data.compareStop_s, Interval=3600));
end Stage04_SolarWindow;