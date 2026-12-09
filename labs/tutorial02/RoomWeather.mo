model RoomWeather
  "The Lesson 01 house as 1R1C, driven by Chicago weather and window sun"

  parameter Real C = HouseData.C
    "Thermal capacitance J/K (room air + concrete slab)";

  parameter Real UA = HouseData.UA
    "Envelope conductance W/K (walls, window, door, ceiling, infiltration)";

  parameter Integer N = WeatherData.N;

  parameter Real dt = WeatherData.dt;

  Real TRoom(
    start=WeatherData.TInitialC + 273.15,
    fixed=true
  );

  Real TRoomF;
  Real TRoomC;

  Real TOut;
  Real TOutC;

  Real QSolar "Sun through the south window W";
  Real QLoss;

  Integer idx;

  Real fraction;

equation

  // Determine current weather interval.

  idx = min(
    N - 1,
    max(1, integer(floor(time / dt)) + 1)
  );

  // Fraction of time between weather samples.

  fraction = time / dt - (idx - 1);

  // Linear interpolation of outdoor temperature and window solar gain.

  TOutC =
    WeatherData.TOutdoorC[idx]
    + fraction *
    (
      WeatherData.TOutdoorC[idx + 1]
      - WeatherData.TOutdoorC[idx]
    );

  QSolar =
    WeatherData.QSolarW[idx]
    + fraction *
    (
      WeatherData.QSolarW[idx + 1]
      - WeatherData.QSolarW[idx]
    );

  TOut = TOutC + 273.15;

  // Envelope heat transfer.

  QLoss = UA * (TRoom - TOut);

  // First law of thermodynamics.

  C * der(TRoom) = QSolar - QLoss;

  // Engineering unit conversions.

  TRoomC = TRoom - 273.15;

  TRoomF = TRoomC * 1.8 + 32;

end RoomWeather;
