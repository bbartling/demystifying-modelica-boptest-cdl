model RoomWeather

  parameter Real C = 1000000
    "Effective thermal capacitance J/K";

  parameter Real UA = 200
    "Effective envelope conductance W/K";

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

  // Linear interpolation of outdoor temperature.

  TOutC =
    WeatherData.TOutdoorC[idx]
    + fraction *
    (
      WeatherData.TOutdoorC[idx + 1]
      - WeatherData.TOutdoorC[idx]
    );

  TOut = TOutC + 273.15;

  // Envelope heat transfer.

  QLoss = UA * (TRoom - TOut);

  // First law of thermodynamics.

  C * der(TRoom) = -QLoss;

  // Engineering unit conversions.

  TRoomC = TRoom - 273.15;

  TRoomF = TRoomC * 1.8 + 32;

end RoomWeather;