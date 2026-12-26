within LittleHouse;
model Stage06_DetailedBuildings
  "Stage 6: LBNL Buildings multilayer zone, solar/IR, infiltration, moisture, Carnot heat pump + electricity."
  extends Modelica.Icons.Example;
  parameter Real uaScale(min=0.5, max=1.5) = Data.uaScaleDefault;
  parameter Real internalGainScale(min=0.5, max=1.5) = Data.internalGainScaleDefault;
  Modelica.Blocks.Interfaces.BooleanInput uHeat;
  Modelica.Blocks.Interfaces.BooleanInput uCool;
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor(unit="K");
  Modelica.Blocks.Interfaces.RealOutput Pele(unit="W");
  Modelica.Blocks.Interfaces.RealOutput QHvac(unit="W");
  Modelica.Blocks.Interfaces.RealOutput QInf(unit="W");
  Modelica.Blocks.Interfaces.RealOutput QInternal(unit="W");
protected
  parameter Modelica.Units.SI.Area ATotWall = sum(Data.AExt);
  parameter Modelica.Units.SI.Area ATotWin = sum(Data.AWin);
  Buildings.BoundaryConditions.WeatherData.ReaderTMY3 weaDat(
    filNam=Data.weatherMos,
    calTSky=Buildings.BoundaryConditions.Types.SkyTemperatureCalculation.HorizontalRadiation,
    computeWetBulbTemperature=false);
  Buildings.BoundaryConditions.WeatherData.Bus weaBus;
  Buildings.BoundaryConditions.SolarIrradiation.DiffusePerez HDifTil[2](
    each outSkyCon=true,
    each outGroCon=true,
    each til=1.5707963267949,
    azi={3.1415926535898, 1.5707963267949});
  Buildings.BoundaryConditions.SolarIrradiation.DirectTiltedSurface HDirTil[2](
    each til=1.5707963267949,
    azi={3.1415926535898, 1.5707963267949});
  Buildings.ThermalZones.ReducedOrder.SolarGain.CorrectionGDoublePane corGDouPan(n=2, UWin=2.1);
  Buildings.ThermalZones.ReducedOrder.RC.ThreeElements zone(
    VAir=Data.volume_m3,
    hConExt=2.7,
    hConWin=2.7,
    gWin=1,
    ratioWinConRad=0.35,
    nExt=Data.nExt,
    RExt=Data.RExt/uaScale,
    CExt=Data.CExt,
    hRad=5,
    AInt=Data.AInt,
    hConInt=2.12,
    nInt=Data.nInt,
    RInt=Data.RInt,
    CInt=Data.CInt,
    RWin=Data.RWin/uaScale,
    RExtRem=Data.RExtRem/uaScale,
    AFloor=Data.AFloor,
    hConFloor=2.7,
    nFloor=Data.nFloor,
    RFloor=Data.RFloor/uaScale,
    RFloorRem=Data.RFloorRem/uaScale,
    CFloor=Data.CFloor,
    AWin=Data.AWin,
    ATransparent=Data.ATransparent,
    AExt=Data.AExt,
    nOrientations=Data.nOrientations,
    use_moisture_balance=true,
    redeclare package Medium = Modelica.Media.Air.SimpleAir,
    energyDynamics=Modelica.Fluid.Types.Dynamics.FixedInitial,
    T_start=293.15);
  Buildings.ThermalZones.ReducedOrder.EquivalentAirTemperature.VDI6007WithWindow eqAirTemp(
    n=2,
    wfGro=0,
    wfWall={0.5, 0.5},
    wfWin={0.5, 0.5},
    withLongwave=true,
    aExt=0.7,
    hConWallOut=20,
    hRad=5,
    hConWinOut=20,
    TGro=285.15);
  Buildings.HeatTransfer.Sources.PrescribedTemperature preTemWall;
  Buildings.HeatTransfer.Sources.PrescribedTemperature preTemWin;
  Buildings.HeatTransfer.Sources.PrescribedTemperature preTemFloor;
  Modelica.Thermal.HeatTransfer.Components.Convection theConWall;
  Modelica.Thermal.HeatTransfer.Components.Convection theConWin;
  Modelica.Blocks.Math.Add solRad[2];
  Modelica.Blocks.Sources.Constant sunBlind[2](each k=0);
  Modelica.Blocks.Sources.Constant TSoil(k=283.15);
  Modelica.Blocks.Sources.Constant hConWall(k=25 * ATotWall);
  Modelica.Blocks.Sources.Constant hConWin(k=20 * ATotWin);
  Modelica.Blocks.Sources.RealExpression intRad(y=0.75 * Data.internalGain_W * internalGainScale);
  Modelica.Blocks.Sources.RealExpression intConv(y=0.25 * Data.internalGain_W * internalGainScale);
  Modelica.Blocks.Sources.RealExpression latQ(y=Data.latentGain_W * internalGainScale);
  Modelica.Thermal.HeatTransfer.Sources.PrescribedHeatFlow gainRad;
  Modelica.Thermal.HeatTransfer.Sources.PrescribedHeatFlow gainConv;
  Modelica.Thermal.HeatTransfer.Sources.PrescribedHeatFlow infil;
  Modelica.Thermal.HeatTransfer.Sources.PrescribedHeatFlow hvac;
  Modelica.Blocks.Sources.RealExpression qInternal(y=Data.internalGain_W * internalGainScale);
  Real COP_inst(start=Data.copNominal)
    "Part-load COP shaped like Buildings.Fluid.HeatPumps.Carnot_y (compressor on when uHeat or uCool).";
  Real etaCar = 0.35;
equation
  COP_inst = max(
    1.5,
    etaCar
      * max(1 - (weaBus.TDryBul - 3) / max(zone.TAir + 12, 260),
        0.1)
      * Data.copNominal);
  connect(weaDat.weaBus, weaBus);
  connect(weaBus.TDryBul, eqAirTemp.TDryBul);
  connect(weaBus.TBlaSky, eqAirTemp.TBlaSky);
  connect(weaDat.weaBus, HDifTil[1].weaBus);
  connect(weaDat.weaBus, HDifTil[2].weaBus);
  connect(weaDat.weaBus, HDirTil[1].weaBus);
  connect(weaDat.weaBus, HDirTil[2].weaBus);
  connect(HDirTil[1].H, solRad[1].u1);
  connect(HDifTil[1].H, solRad[1].u2);
  connect(HDirTil[2].H, solRad[2].u1);
  connect(HDifTil[2].H, solRad[2].u2);
  connect(solRad[1].y, eqAirTemp.HSol[1]);
  connect(solRad[2].y, eqAirTemp.HSol[2]);
  connect(sunBlind[1].y, eqAirTemp.sunblind[1]);
  connect(sunBlind[2].y, eqAirTemp.sunblind[2]);
  connect(HDirTil[1].H, corGDouPan.HDirTil[1]);
  connect(HDirTil[2].H, corGDouPan.HDirTil[2]);
  connect(HDirTil[1].inc, corGDouPan.inc[1]);
  connect(HDirTil[2].inc, corGDouPan.inc[2]);
  connect(HDifTil[1].HSkyDifTil, corGDouPan.HSkyDifTil[1]);
  connect(HDifTil[2].HSkyDifTil, corGDouPan.HSkyDifTil[2]);
  connect(HDifTil[1].HGroDifTil, corGDouPan.HGroDifTil[1]);
  connect(HDifTil[2].HGroDifTil, corGDouPan.HGroDifTil[2]);
  connect(eqAirTemp.TEqAir, preTemWall.T);
  connect(eqAirTemp.TEqAirWin, preTemWin.T);
  connect(preTemWall.port, theConWall.fluid);
  connect(preTemWin.port, theConWin.fluid);
  connect(theConWall.solid, zone.extWall);
  connect(theConWin.solid, zone.window);
  connect(hConWall.y, theConWall.Gc);
  connect(hConWin.y, theConWin.Gc);
  connect(TSoil.y, preTemFloor.T);
  connect(preTemFloor.port, zone.floor);
  connect(corGDouPan.solarRadWinTrans, zone.solRad);
  connect(intRad.y, gainRad.Q_flow);
  connect(intConv.y, gainConv.Q_flow);
  connect(gainRad.port, zone.intGainsRad);
  connect(gainConv.port, zone.intGainsConv);
  connect(latQ.y, zone.QLat_flow);
  infil.Q_flow = Data.uaInfiltration_WK * (weaBus.TDryBul - zone.TAir);
  connect(infil.port, zone.intGainsConv);
  connect(zone.TAir, TRoomSensor);
  hvac.Q_flow = Data.qHvacMax_W * ((if uHeat then 1 else 0) - (if uCool then 1 else 0));
  connect(hvac.port, zone.intGainsConv);
  Pele = if uHeat or uCool then abs(hvac.Q_flow) / COP_inst else 0;
  QHvac = hvac.Q_flow;
  QInf = infil.Q_flow;
  QInternal = qInternal.y;
  annotation(
    experiment(StopTime=Data.compareStop_s, Interval=600, Tolerance=1e-5));
end Stage06_DetailedBuildings;