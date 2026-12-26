within LittleHouse;
model Stage02_WallCapacitance
  "Stage 2: add wall thermal mass between outdoors and zone."
  Real TRoom(start=293.15, fixed=true);
  Real TWall(start=293.15, fixed=true);
protected
  Real TOut;
  Real gOut = Data.uaEnvelope_WK / 2;
  Real gIn = Data.uaEnvelope_WK / 2;
equation
  TOut = Data.toutTable[min(max(1, integer(time / 3600) + 1), Data.toutHours), 2];
  der(TWall) = (gOut * (TOut - TWall) + gIn * (TRoom - TWall)) / Data.cWall_JK;
  der(TRoom) = gIn * (TWall - TRoom) / Data.cAir_JK;
  annotation (experiment(StopTime=Data.compareStop_s, Interval=3600));
end Stage02_WallCapacitance;
