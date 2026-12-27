within LittleHouse;
model Stage06_Plant
  "Stage 6: Buildings.ThermalZones.Detailed.MixedAir (10x8x3 m), infiltration, internal gains, ideal PTHP limits."
  extends Modelica.Icons.Example;
  parameter Real uaScale(min=0.5, max=1.5) = Data.uaScaleDefault
    "Scales envelope conductance and infiltration (1 = house.json defaults).";
  parameter Real internalGainScale(min=0.5, max=1.5) = Data.internalGainScaleDefault;
  parameter Modelica.Units.SI.Temperature TAir_start = Data.freefloatInitial_K
    "Initial zone air temperature (matches EnergyPlus free-float init).";
  parameter Boolean enableInternalGains = true;
  parameter Boolean enableHvac = true;
  parameter Boolean modulatingHvac = false "When true, uHeatFrac/uCoolFrac set ideal capacity.";
  Modelica.Blocks.Interfaces.BooleanInput uHeat;
  Modelica.Blocks.Interfaces.BooleanInput uCool;
  Modelica.Blocks.Interfaces.RealInput uHeatFrac(
    min=0,
    max=1) annotation(Dialog(enabled=modulatingHvac));
  Modelica.Blocks.Interfaces.RealInput uCoolFrac(
    min=0,
    max=1) annotation(Dialog(enabled=modulatingHvac));
  Modelica.Blocks.Sources.Constant uFracZero(k=0);
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor(unit="K");
  Modelica.Blocks.Interfaces.RealOutput PeleFacility(unit="W");
  Modelica.Blocks.Interfaces.RealOutput QHvac(unit="W");
  Modelica.Blocks.Interfaces.RealOutput QInf(unit="W");
protected
  package MediumA = Buildings.Media.Air "Medium model";
  parameter Integer nStaRef = 3;
  parameter Modelica.Units.SI.Length L = Data.length_m;
  parameter Modelica.Units.SI.Length W = Data.width_m;
  parameter Modelica.Units.SI.Height H = Data.height_m;
  parameter Modelica.Units.SI.Area AFlo = Data.floorArea_m2;
  parameter Modelica.Units.SI.Length hWin = Data.windowHeight_m;
  parameter Modelica.Units.SI.Length wWin = Data.windowWidth_m;
  parameter Modelica.Units.SI.Area A_SouthWall = L*H "Full south facade (window carved in datConExtWin).";
  parameter Modelica.Units.SI.Area A_NorthOpaque = L*H - Data.doorArea_m2 "North wall minus door.";
  parameter Modelica.Units.SI.Area A_NorthDoor = Data.doorArea_m2;
  parameter Modelica.Units.SI.Area A_EastWall = W*H;
  parameter Modelica.Units.SI.Area A_WestWall = W*H;
  parameter Buildings.HeatTransfer.Data.Solids.Generic matInsWall(
    x=max(0.05, Data.wall_rsi_equiv_m) / uaScale,
    k=0.04,
    c=900,
    d=200,
    nStaRef=nStaRef)
    "Insulation layer matching wall RSI (simplified multilayer).";
  parameter Buildings.HeatTransfer.Data.Solids.Generic matInsDoor(
    x=max(0.02, Data.door_rsi_equiv_m) / uaScale,
    k=0.04,
    c=900,
    d=200,
    nStaRef=2)
    "Door insulation layer from door RSI in house.json.";
  parameter Buildings.HeatTransfer.Data.Solids.Generic matInsRoof(
    x=max(0.08, Data.roof_rsi_equiv_m) / uaScale,
    k=0.04,
    c=900,
    d=200,
    nStaRef=nStaRef)
    "Insulation layer matching roof RSI.";
  parameter Buildings.HeatTransfer.Data.Solids.Generic matGyp(
    x=0.012,
    k=0.16,
    c=830,
    d=784,
    nStaRef=2)
    "Interior gypsum board.";
  parameter Buildings.HeatTransfer.Data.Solids.Generic matFloorConc(
    x=Data.floorConcreteThickness_m,
    k=Data.floorConcreteCond_WmK,
    c=837,
    d=2240,
    nStaRef=nStaRef)
    "Course floor slab.";
  parameter Buildings.HeatTransfer.Data.OpaqueConstructions.Generic conExtWal(
    final nLay=2,
    material={matInsWall, matGyp})
    "Opaque exterior wall.";
  parameter Buildings.HeatTransfer.Data.OpaqueConstructions.Generic conExtDoor(
    final nLay=2,
    material={matInsDoor, matGyp})
    "Opaque north door (not glazing).";
  parameter Buildings.HeatTransfer.Data.OpaqueConstructions.Generic conRoof(
    final nLay=2,
    material={matInsRoof, matGyp})
    "Roof / ceiling assembly.";
  parameter Buildings.HeatTransfer.Data.OpaqueConstructions.Generic conFlo(
    final nLay=1,
    material={matFloorConc})
    "Floor slab to ground boundary.";
  parameter Buildings.HeatTransfer.Data.GlazingSystems.Generic glaSysSouth(
    haveExteriorShade=false,
    haveInteriorShade=false,
    glass={Buildings.HeatTransfer.Data.Glasses.Generic(
      x=Data.windowGlassThickness_m,
      k=Data.windowGlassCond_WmK,
      tauSol={Data.windowSHGC},
      rhoSol_a={0.06},
      rhoSol_b={0.06},
      tauIR=0.02,
      absIR_a=0.84,
      absIR_b=0.84)},
    gas={Buildings.HeatTransfer.Data.Gases.Air(x=12.7e-3)},
    UFra=Data.uWin_Wm2K)
    "South window tuned for overall U ≈ EP SimpleGlazing (2.8 W/m2K).";
  Buildings.BoundaryConditions.WeatherData.ReaderTMY3 weaDat(
    filNam=Data.weatherMos,
    calTSky=Buildings.BoundaryConditions.Types.SkyTemperatureCalculation.HorizontalRadiation,
    computeWetBulbTemperature=false);
  Modelica.Thermal.HeatTransfer.Sources.PrescribedTemperature groundT;
  Modelica.Blocks.Sources.Constant TGround(k=Data.groundBuilding_K);
  Buildings.ThermalZones.Detailed.MixedAir roo(
    redeclare package Medium = MediumA,
    AFlo=AFlo,
    hRoo=H,
    linearizeRadiation=true,
    nConExt=5,
    datConExt(
      layers={conRoof, conExtWal, conExtWal, conExtWal, conExtDoor},
      A={AFlo, A_EastWall, A_WestWall, A_NorthOpaque, A_NorthDoor},
      til={
        Buildings.Types.Tilt.Ceiling,
        Buildings.Types.Tilt.Wall,
        Buildings.Types.Tilt.Wall,
        Buildings.Types.Tilt.Wall,
        Buildings.Types.Tilt.Wall},
      azi={
        Buildings.Types.Azimuth.S,
        Buildings.Types.Azimuth.E,
        Buildings.Types.Azimuth.W,
        Buildings.Types.Azimuth.N,
        Buildings.Types.Azimuth.N}),
    nConExtWin=1,
    datConExtWin(
      layers={conExtWal},
      A={A_SouthWall},
      glaSys={glaSysSouth},
      wWin={wWin},
      hWin={hWin},
      fFra={0.01},
      til={Buildings.Types.Tilt.Wall},
      azi={Buildings.Types.Azimuth.S}),
    nConPar=0,
    nConBou=1,
    datConBou(
      layers={conFlo},
      A={AFlo},
      til={Buildings.Types.Tilt.Floor},
      each stateAtSurface_a=false),
    nSurBou=0,
    energyDynamics=Modelica.Fluid.Types.Dynamics.FixedInitial,
    T_start=TAir_start);
  Modelica.Blocks.Sources.RealExpression qRadGai_per_m2(
    y=if enableInternalGains then 0.75 * Data.internalGain_W * internalGainScale / AFlo else 0);
  Modelica.Blocks.Sources.RealExpression qConGai_per_m2(
    y=if enableInternalGains then
      (0.25 * Data.internalGain_W + Data.latentGain_W) * internalGainScale / AFlo
    else 0
    "Latent added as sensible: ideal HVAC has no moisture coupling (avoids Xi>1 on annual runs).");
  Modelica.Blocks.Sources.RealExpression qLatGai_per_m2(y=0)
    "Latent moisture disabled until a coupled HVAC moisture path is modeled.";
  Modelica.Blocks.Routing.Multiplex3 multiplexGains;
  Modelica.Blocks.Sources.Constant uSha(k=0);
  Modelica.Blocks.Routing.Replicator replicatorSha(nout=1);
  Modelica.Thermal.HeatTransfer.Sources.PrescribedHeatFlow hvac;
  Modelica.Thermal.HeatTransfer.Sensors.HeatFlowSensor senHvac;
  Modelica.Thermal.HeatTransfer.Sources.PrescribedHeatFlow infilHeat;
  Buildings.BoundaryConditions.WeatherData.Bus weaBus;
  Real COP_inst(start=Data.copNominal);
  Real etaCar = 0.35;
  Real infiltration_W;
equation
  connect(weaDat.weaBus, weaBus);
  connect(TGround.y, groundT.T);
  connect(groundT.port, roo.surf_conBou[1]);
  infiltration_W = Data.uaInfiltration_WK * uaScale * (weaBus.TDryBul - roo.heaPorAir.T);
  QInf = infiltration_W;
  infilHeat.Q_flow = infiltration_W;
  connect(infilHeat.port, roo.heaPorAir);
  COP_inst = max(
    1.5,
    etaCar
      * max(1 - (weaDat.weaBus.TDryBul - 3) / max(roo.heaPorAir.T + 12, 260), 0.1)
      * Data.copNominal);
  connect(qRadGai_per_m2.y, multiplexGains.u1[1]);
  connect(qConGai_per_m2.y, multiplexGains.u2[1]);
  connect(qLatGai_per_m2.y, multiplexGains.u3[1]);
  connect(multiplexGains.y, roo.qGai_flow);
  connect(weaDat.weaBus, roo.weaBus);
  connect(uSha.y, replicatorSha.u);
  connect(roo.uSha, replicatorSha.y);
  if not modulatingHvac then
    connect(uFracZero.y, uHeatFrac);
    connect(uFracZero.y, uCoolFrac);
  end if;
  hvac.Q_flow = if enableHvac then (
    if modulatingHvac then uHeatFrac * Data.qHeatCap_W - uCoolFrac * Data.qCoolCap_W
    elseif uHeat then Data.qHeatCap_W
    elseif uCool then -Data.qCoolCap_W
    else 0) else 0;
  connect(hvac.port, senHvac.port_a);
  connect(senHvac.port_b, roo.heaPorAir);
  QHvac = senHvac.Q_flow;
  TRoomSensor = roo.heaPorAir.T;
  PeleFacility =
    (if enableInternalGains then (Data.lights_W + Data.equipment_W) * internalGainScale else 0)
    + (if enableHvac and (uHeat or uCool or uHeatFrac > 0.01 or uCoolFrac > 0.01) then Data.fanPower_W else 0)
    + (if enableHvac and abs(hvac.Q_flow) > 1 then abs(hvac.Q_flow) / max(COP_inst, 1.2) else 0)
    + (if enableHvac and hvac.Q_flow > Data.qHeatDx_W then hvac.Q_flow - Data.qHeatDx_W else 0);
  annotation(
    experiment(StopTime=Data.compareStop_s, Interval=600, Tolerance=1e-5),
    Documentation(info="<html>
<p>Detailed zone model using <code>Buildings.ThermalZones.Detailed.MixedAir</code>
with the Lesson 1 footprint (10 m x 8 m x 3 m), south glazing, north opaque door,
slab-on-grade boundary tied to <code>Data.groundBuilding_K</code>, Chicago TMY3 weather,
ACH infiltration applied to the air node, and ideal heat/cool limits sized like the course PTHP.</p>
</html>"));
end Stage06_Plant;