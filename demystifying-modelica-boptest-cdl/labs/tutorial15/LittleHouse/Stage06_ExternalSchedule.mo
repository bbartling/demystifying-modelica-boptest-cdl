within LittleHouse;
model Stage06_ExternalSchedule
  "Replay edge Boolean schedule (from Python CDL co-sim) on the detailed plant."
  EdgeScheduleImpl sched;
  Stage06_DetailedBuildings plant;

equation
  connect(sched.uHeat, plant.uHeat);
  connect(sched.uCool, plant.uCool);
  annotation(experiment(StopTime=Data.compareStop_s, Interval=600));
end Stage06_ExternalSchedule;