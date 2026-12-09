model RoomHeating
  "The Lesson 01 house with its design heater running flat out"

  parameter Real C = HouseData.C "Thermal capacitance J/K";
  parameter Real UA = HouseData.UA "Envelope conductance W/K";
  parameter Real TOut = 273.15 "Outdoor temperature K (0 C)";
  parameter Real QHeater = HouseData.QHeater "Heating capacity W";

  Real TRoom(start=HouseData.TSetC + 273.15, fixed=true);
  Real TRoomF;
  Real QLoss;

equation

  QLoss = UA * (TRoom - TOut);

  C * der(TRoom) = QHeater - QLoss;

  TRoomF = (TRoom - 273.15) * 1.8 + 32;

end RoomHeating;
