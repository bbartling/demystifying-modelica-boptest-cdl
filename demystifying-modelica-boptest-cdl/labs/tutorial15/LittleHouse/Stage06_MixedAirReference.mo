within LittleHouse;
model Stage06_MixedAirReference
  "Optional smoke: LBNL detailed MixedAir example (office geometry, not little-house footprint)."
  extends Buildings.ThermalZones.Detailed.Examples.MixedAirFreeResponse;
  annotation(experiment(StopTime=172800, Interval=3600, Tolerance=1e-6));
end Stage06_MixedAirReference;