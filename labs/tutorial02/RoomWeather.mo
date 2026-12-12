model RoomWeather
  "The Lesson 01 house as 1R1C, driven by Chicago weather and window sun"

  parameter Real C = HouseData.C
    "Thermal capacitance J/K (room air + concrete slab)";

  parameter Real UA = HouseData.UA
    "Envelope conductance W/K (walls, window, door, ceiling, infiltration)";

  parameter Integer N = WeatherData.N;

  parameter Real dt = WeatherData.dt;

  parameter Real tau(unit="s") = C / UA;
  parameter Real alpha = tau / dt * (1 - exp(-dt / tau));
  parameter Real firstEffectiveC = WeatherData.TOutdoorC[1] + WeatherData.QSolarW[1] * tau / C;
  Real TRoom(
    start=firstEffectiveC + (WeatherData.TInitialC - firstEffectiveC) / alpha + 273.15,
    fixed=true
  );

  Real TRoomF;
  Real TRoomC;

  Real TOut;
  Real TOutC;

  Real QSolar "Sun through the south window W";
  Real QLoss;

  Integer idx;


equation

  // Determine current weather interval.

  idx = min(N, max(1, integer(floor(time / dt)) + 1));

  // EnergyPlus values are interval means, held over their matching interval.
  TOutC = WeatherData.TOutdoorC[idx];
  QSolar = WeatherData.QSolarW[idx];

  TOut = TOutC + 273.15;

  // Envelope heat transfer.

  QLoss = UA * (TRoom - TOut);

  // First law of thermodynamics.

  C * der(TRoom) = QSolar - QLoss;

  // Engineering unit conversions.

  TRoomC = TRoom - 273.15;

  TRoomF = TRoomC * 1.8 + 32;

end RoomWeather;
