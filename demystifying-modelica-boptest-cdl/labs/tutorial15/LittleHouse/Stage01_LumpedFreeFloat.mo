within LittleHouse;
model Stage01_LumpedFreeFloat
  "Stage 1: one zone capacitance against hourly outdoor dry-bulb."
  Real TRoom(start=293.15, fixed=true);
protected
  Real TOut "Outdoor air temperature for the current hour";
equation
  TOut = Data.toutTable[min(max(1, integer(time / 3600) + 1), Data.toutHours), 2];
  der(TRoom) = Data.uaEnvelope_WK * (TOut - TRoom) / Data.cAir_JK;
  annotation (experiment(StopTime=Data.compareStop_s, Interval=3600));
end Stage01_LumpedFreeFloat;