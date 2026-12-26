within LittleHouse;
model Stage06_Plant
  "Stage 6: Buildings RC envelope (4 facades + roof), solar/IR, infiltration, PTHP-sized HVAC + facility electricity."
  extends Modelica.Icons.Example;
  parameter Real uaScale(min=0.5, max=1.5) = Data.uaScaleDefault;
  parameter Real internalGainScale(min=0.5, max=1.5) = Data.internalGainScaleDefault;
  parameter Boolean enableInternalGains = true;
  parameter Boolean enableHvac = true;
  Modelica.Blocks.Interfaces.BooleanInput uHeat;
  Modelica.Blocks.Interfaces.BooleanInput uCool;
  Modelica.Blocks.Interfaces.RealOutput TRoomSensor(unit="K");
  Modelica.Blocks.Interfaces.RealOutput PeleFacility(unit="W");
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
  Buildings.BoundaryConditions.SolarIrradiation.DiffusePerez HDifTil[4](
    each outSkyCon=true,
    each outGroCon=true,
    each til=1.5707963267949,
    azi={0, 3.1415926535898, 1.5707963267949, -1.5707963267949});
  Buildings.BoundaryConditions.SolarIrradiation.DirectTiltedSurface HDirTil[4](
    each til=1.5707963267949,
    azi={0, 3.1415926535898, 1.5707963267949, -1.5707963267949});
  Buildings.ThermalZones.ReducedOrder.SolarGain.CorrectionGDoublePane corGDouPan(
    n=4,
    UWin=Data.uWin_Wm2K);
  Buildings.ThermalZones.ReducedOrder.RC.FourElements zone(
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
    ARoof=Data.ARoof,
    nRoof=Data.nRoof,
    RRoof=Data.RRoof/uaScale,
    CRoof=Data.CRoof,
    RRoofRem=Data.RRoofRem/uaScale,
    hConRoof=2.7,
    AWin=Data.AWin,
    ATransparent=Data.ATransparent,
    AExt=Data.AExt,
    nOrientations=Data.nOrientations,
    use_moisture_balance=true,
    redeclare package Medium = Modelica.Media.Air.SimpleAir,
    energyDynamics=Modelica.Fluid.Types.Dynamics.FixedInitial,
    T_start=293.15);
  Buildings.ThermalZones.ReducedOrder.EquivalentAirTemperature.VDI6007WithWindow eqAirTemp(
    n=4,
    wfGro=0,
    wfWall={0.25, 0.25, 0.25, 0.25},
    wfWin={0.25, 0.25, 0.25, 0.25},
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
  Modelica.Blocks.Math.Add solRad[4];
  Modelica.Blocks.Sources.Constant sunBlind[4](each k=0);
  Modelica.Blocks.Sources.Constant TSoil(k=283.15);
  Modelica.Blocks.Sources.Constant hConWall(k=25 * ATotWall);
  Modelica.Blocks.Sources.Constant hConWin(k=20 * ATotWin);
  Modelica.Blocks.Sources.RealExpression intRad(
    y=if enableInternalGains then 0.75 * Data.internalGain_W * internalGainScale else 0);
  Modelica.Blocks.Sources.RealExpression intConv(
    y=if enableInternalGains then 0.25 * Data.internalGain_W * internalGainScale else 0);
  Modelica.Blocks.Sources.RealExpression latQ(
    y=if enableInternalGains then Data.latentGain_W * internalGainScale else 0);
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
  connect(weaDat.weaBus, HDifTil[3].weaBus);
  connect(weaDat.weaBus, HDifTil[4].weaBus);
  connect(weaDat.weaBus, HDirTil[1].weaBus);
  connect(weaDat.weaBus, HDirTil[2].weaBus);
  connect(weaDat.weaBus, HDirTil[3].weaBus);
  connect(weaDat.weaBus, HDirTil[4].weaBus);
  connect(HDirTil[1].H, solRad[1].u1);
  connect(HDifTil[1].H, solRad[1].u2);
  connect(HDirTil[2].H, solRad[2].u1);
  connect(HDifTil[2].H, solRad[2].u2);
  connect(HDirTil[3].H, solRad[3].u1);
  connect(HDifTil[3].H, solRad[3].u2);
  connect(HDirTil[4].H, solRad[4].u1);
  connect(HDifTil[4].H, solRad[4].u2);
  connect(solRad[1].y, eqAirTemp.HSol[1]);
  connect(solRad[2].y, eqAirTemp.HSol[2]);
  connect(solRad[3].y, eqAirTemp.HSol[3]);
  connect(solRad[4].y, eqAirTemp.HSol[4]);
  connect(sunBlind[1].y, eqAirTemp.sunblind[1]);
  connect(sunBlind[2].y, eqAirTemp.sunblind[2]);
  connect(sunBlind[3].y, eqAirTemp.sunblind[3]);
  connect(sunBlind[4].y, eqAirTemp.sunblind[4]);
  connect(HDirTil[1].H, corGDouPan.HDirTil[1]);
  connect(HDirTil[2].H, corGDouPan.HDirTil[2]);
  connect(HDirTil[3].H, corGDouPan.HDirTil[3]);
  connect(HDirTil[4].H, corGDouPan.HDirTil[4]);
  connect(HDirTil[1].inc, corGDouPan.inc[1]);
  connect(HDirTil[2].inc, corGDouPan.inc[2]);
  connect(HDirTil[3].inc, corGDouPan.inc[3]);
  connect(HDirTil[4].inc, corGDouPan.inc[4]);
  connect(HDifTil[1].HSkyDifTil, corGDouPan.HSkyDifTil[1]);
  connect(HDifTil[2].HSkyDifTil, corGDouPan.HSkyDifTil[2]);
  connect(HDifTil[3].HSkyDifTil, corGDouPan.HSkyDifTil[3]);
  connect(HDifTil[4].HSkyDifTil, corGDouPan.HSkyDifTil[4]);
  connect(HDifTil[1].HGroDifTil, corGDouPan.HGroDifTil[1]);
  connect(HDifTil[2].HGroDifTil, corGDouPan.HGroDifTil[2]);
  connect(HDifTil[3].HGroDifTil, corGDouPan.HGroDifTil[3]);
  connect(HDifTil[4].HGroDifTil, corGDouPan.HGroDifTil[4]);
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
  hvac.Q_flow = if enableHvac then (if uHeat then Data.qHeatCap_W elseif uCool then -Data.qCoolCap_W else 0) else 0;
  connect(hvac.port, zone.intGainsConv);
  PeleFacility = (if enableInternalGains then (Data.lights_W + Data.equipment_W) * internalGainScale else 0)
    + (if enableHvac and (uHeat or uCool) then Data.fanPower_W else 0)
    + (if enableHvac and (uHeat or uCool) then abs(hvac.Q_flow) / max(COP_inst, 1.2) else 0)
    + (if enableHvac and uHeat and abs(hvac.Q_flow) > Data.qHeatDx_W then abs(hvac.Q_flow) - Data.qHeatDx_W else 0);
  QHvac = hvac.Q_flow;
  QInf = infil.Q_flow;
  QInternal = qInternal.y;
  annotation(
    experiment(StopTime=Data.compareStop_s, Interval=600, Tolerance=1e-5));
end Stage06_Plant;