model RoomWeather
  "Single state building thermal response (1R1C)."
  parameter Real tau(unit="s", min=1) = 5000;
  parameter Integer N = WeatherData.N;
  parameter Real dt(unit="s") = WeatherData.dt;
  Real TRoomC(start=WeatherData.TInitialC, fixed=true);
  Real TRoomF;
  Real TOutC;
  Integer idx;
  Real fraction;
equation
  idx = min(N-1, max(1, integer(floor(time/dt))+1));
  fraction = time/dt-(idx-1);
  TOutC = WeatherData.TOutdoorC[idx]
    + fraction*(WeatherData.TOutdoorC[idx+1]-WeatherData.TOutdoorC[idx]);
  der(TRoomC) = (TOutC-TRoomC)/tau;
  TRoomF = 1.8*TRoomC+32;
end RoomWeather;
