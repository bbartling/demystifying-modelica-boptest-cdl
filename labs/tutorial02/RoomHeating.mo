model RoomHeating

  parameter Real C = 1000000 "Thermal capacitance J/K";
  parameter Real UA = 200 "Envelope conductance W/K";
  parameter Real TOut = 273.15 "Outdoor temperature K";
  parameter Real QHeater = 6000 "Heating capacity W";

  Real TRoom(start=294.15, fixed=true);
  Real TRoomF;
  Real QLoss;

equation

  QLoss = UA * (TRoom - TOut);

  C * der(TRoom) = QHeater - QLoss;

  TRoomF = (TRoom - 273.15) * 1.8 + 32;

end RoomHeating;