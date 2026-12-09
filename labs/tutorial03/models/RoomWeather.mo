model RoomWeather
  "The Lesson 01 house as one thermal state (1R1C), calibrated through tau."
  parameter Real tau(unit="s", min=1) = HouseData.C/HouseData.UA
    "Time constant C/UA; the physics value from Lesson 02 until calibrated";
  parameter Real C(unit="J/K") = HouseData.C "Capacitance, fixed from the house";
  parameter Integer N = WeatherData.N;
  parameter Real dt(unit="s") = WeatherData.dt;
  Real TRoomC(start=WeatherData.TInitialC, fixed=true);
  Real TRoomF;
  Real TOutC;
  Real QSolar(unit="W") "Sun through the south window";
  Integer idx;
  Real fraction;
equation
  idx = min(N-1, max(1, integer(floor(time/dt))+1));
  fraction = time/dt-(idx-1);
  TOutC = WeatherData.TOutdoorC[idx]
    + fraction*(WeatherData.TOutdoorC[idx+1]-WeatherData.TOutdoorC[idx]);
  QSolar = WeatherData.QSolarW[idx]
    + fraction*(WeatherData.QSolarW[idx+1]-WeatherData.QSolarW[idx]);
  der(TRoomC) = (TOutC-TRoomC)/tau + QSolar/C;
  TRoomF = 1.8*TRoomC+32;
end RoomWeather;
