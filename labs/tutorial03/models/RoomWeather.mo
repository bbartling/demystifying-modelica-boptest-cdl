model RoomWeather
  "The Lesson 01 house as one thermal state (1R1C), calibrated through tau."
  parameter Real tau(unit="s", min=1) = HouseData.C/HouseData.UA
    "Time constant C/UA; the physics value from Lesson 02 until calibrated";
  parameter Real C(unit="J/K") = HouseData.C "Capacitance, fixed from the house";
  parameter Integer N = WeatherData.N;
  parameter Real dt(unit="s") = WeatherData.dt;
  parameter Real alpha = tau / dt * (1 - exp(-dt / tau));
  parameter Real firstEffectiveC = WeatherData.TOutdoorC[1] + WeatherData.QSolarW[1] * tau / C;
  Real TRoomC(start=firstEffectiveC + (WeatherData.TInitialC - firstEffectiveC) / alpha, fixed=true);
  Real TRoomF;
  Real TOutC;
  Real QSolar(unit="W") "Sun through the south window";
  Integer idx;
equation
  idx = min(N, max(1, integer(floor(time/dt))+1));
  // EnergyPlus values are interval means, held over their matching interval.
  TOutC = WeatherData.TOutdoorC[idx];
  QSolar = WeatherData.QSolarW[idx];
  der(TRoomC) = (TOutC-TRoomC)/tau + QSolar/C;
  TRoomF = 1.8*TRoomC+32;
end RoomWeather;
