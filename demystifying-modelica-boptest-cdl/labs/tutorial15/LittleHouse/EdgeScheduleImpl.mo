within LittleHouse;
model EdgeScheduleImpl "Placeholder edge schedule (no heat/cool) until write_edge_schedule.py runs."
  extends EdgeSchedule;
equation
  uHeat = false;
  uCool = false;
end EdgeScheduleImpl;
