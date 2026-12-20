# Equipment in EnergyPlus 26.1 examples

Selected IDF object families only. Names are search keys, not proof of API access. See [the lab](README.md) for the runtime test.

| Example | Object | Count | First name |
| --- | --- | --- | --- |
| HeatPump | AirLoopHVAC | 1 | Typical Terminal Reheat 1 |
| HeatPump | AirLoopHVAC:ControllerList | 1 | OA Sys 1 Controllers |
| HeatPump | AirLoopHVAC:OutdoorAirSystem | 1 | OA Sys 1 |
| HeatPump | AirLoopHVAC:OutdoorAirSystem:EquipmentList | 1 | OA Sys 1 Equipment |
| HeatPump | AirLoopHVAC:ReturnPath | 1 | HeatPumpReturnPath |
| HeatPump | AirLoopHVAC:SupplyPath | 1 | HeatPumpSupplyPath |
| HeatPump | AirLoopHVAC:UnitaryHeatPump:AirToAir | 1 | DXAC Heat Pump 1 |
| HeatPump | AirLoopHVAC:ZoneMixer | 1 | Zone Return Air Mixer |
| HeatPump | AirLoopHVAC:ZoneSplitter | 1 | Zone Supply Air Splitter |
| HeatPump | AirTerminal:SingleDuct:ConstantVolume:NoReheat | 3 | Zone1DirectAir |
| HeatPump | Coil:Cooling:DX:SingleSpeed | 1 | Heat Pump ACDXCoil 1 |
| HeatPump | Coil:Heating:DX:SingleSpeed | 1 | Heat Pump DX Heating Coil 1 |
| HeatPump | Coil:Heating:Fuel | 1 | Heat Pump DX Supp Heating Coil 1 |
| HeatPump | Controller:OutdoorAir | 1 | OA Controller 1 |
| HeatPump | Fan:OnOff | 1 | Supply Fan 1 |
| HeatPump | ZoneControl:Thermostat | 1 | Zone 2 Thermostat |
| HeatPump | ZoneHVAC:AirDistributionUnit | 3 | Zone1DirectAir ADU |
| HeatPump | ZoneHVAC:EquipmentConnections | 3 | West Zone |
| HeatPump | ZoneHVAC:EquipmentList | 3 | Zone1Equipment |
| MultiSpeedHeatPump | AirLoopHVAC | 1 | Typical Terminal Reheat 1 |
| MultiSpeedHeatPump | AirLoopHVAC:ControllerList | 1 | OA Sys 1 Controllers |
| MultiSpeedHeatPump | AirLoopHVAC:OutdoorAirSystem | 1 | OA Sys 1 |
| MultiSpeedHeatPump | AirLoopHVAC:OutdoorAirSystem:EquipmentList | 1 | OA Sys 1 Equipment |
| MultiSpeedHeatPump | AirLoopHVAC:ReturnPath | 1 | HeatPumpReturnPath |
| MultiSpeedHeatPump | AirLoopHVAC:SupplyPath | 1 | HeatPumpSupplyPath |
| MultiSpeedHeatPump | AirLoopHVAC:UnitaryHeatPump:AirToAir:MultiSpeed | 1 | DXAC Heat Pump 1 |
| MultiSpeedHeatPump | AirLoopHVAC:ZoneMixer | 1 | Zone Return Air Mixer |
| MultiSpeedHeatPump | AirLoopHVAC:ZoneSplitter | 1 | Zone Supply Air Splitter |
| MultiSpeedHeatPump | AirTerminal:SingleDuct:ConstantVolume:NoReheat | 3 | Zone1DirectAir |
| MultiSpeedHeatPump | Coil:Cooling:DX:MultiSpeed | 1 | Heat Pump ACDXCoil 1 |
| MultiSpeedHeatPump | Coil:Heating:DX:MultiSpeed | 1 | Heat Pump DX Heating Coil 1 |
| MultiSpeedHeatPump | Coil:Heating:Fuel | 1 | Supp Gas Heating Coil 1 |
| MultiSpeedHeatPump | Controller:OutdoorAir | 1 | OA Controller 1 |
| MultiSpeedHeatPump | Fan:OnOff | 1 | Supply Fan 1 |
| MultiSpeedHeatPump | ZoneControl:Thermostat | 1 | Zone 2 Thermostat |
| MultiSpeedHeatPump | ZoneHVAC:AirDistributionUnit | 3 | Zone1DirectAir ADU |
| MultiSpeedHeatPump | ZoneHVAC:EquipmentConnections | 3 | West Zone |
| MultiSpeedHeatPump | ZoneHVAC:EquipmentList | 3 | Zone1Equipment |
| RefBldgSmallOfficeNew2004_Chicago | AirLoopHVAC | 5 | PSZ-AC:1 |
| RefBldgSmallOfficeNew2004_Chicago | AirLoopHVAC:ControllerList | 5 | PSZ-AC:1_OA_Controllers |
| RefBldgSmallOfficeNew2004_Chicago | AirLoopHVAC:OutdoorAirSystem | 5 | PSZ-AC:1_OA |
| RefBldgSmallOfficeNew2004_Chicago | AirLoopHVAC:OutdoorAirSystem:EquipmentList | 5 | PSZ-AC:1_OA_Equipment |
| RefBldgSmallOfficeNew2004_Chicago | AirLoopHVAC:ReturnPath | 5 | PSZ-AC:1 Return Air Path |
| RefBldgSmallOfficeNew2004_Chicago | AirLoopHVAC:SupplyPath | 5 | PSZ-AC:1 |
| RefBldgSmallOfficeNew2004_Chicago | AirLoopHVAC:ZoneMixer | 5 | PSZ-AC:1 Return Air Mixer |
| RefBldgSmallOfficeNew2004_Chicago | AirLoopHVAC:ZoneSplitter | 5 | PSZ-AC:1 Supply Air Splitter |
| RefBldgSmallOfficeNew2004_Chicago | AirTerminal:SingleDuct:ConstantVolume:NoReheat | 5 | Core_ZN Direct Air |
| RefBldgSmallOfficeNew2004_Chicago | Coil:Cooling:DX:SingleSpeed | 5 | PSZ-AC:1_CoolC DXCoil |
| RefBldgSmallOfficeNew2004_Chicago | Coil:Heating:Fuel | 5 | PSZ-AC:1_HeatC |
| RefBldgSmallOfficeNew2004_Chicago | Controller:OutdoorAir | 5 | PSZ-AC:1_OA_Controller |
| RefBldgSmallOfficeNew2004_Chicago | Fan:ConstantVolume | 4 | PSZ-AC:2_Fan |
| RefBldgSmallOfficeNew2004_Chicago | Fan:SystemModel | 1 | PSZ-AC:1_Fan |
| RefBldgSmallOfficeNew2004_Chicago | PlantLoop | 1 | SWHSys1 |
| RefBldgSmallOfficeNew2004_Chicago | Pump:ConstantSpeed | 1 | SWHSys1 Pump |
| RefBldgSmallOfficeNew2004_Chicago | SetpointManager:MixedAir | 15 | PSZ-AC:1_CoolC SAT Manager |
| RefBldgSmallOfficeNew2004_Chicago | SetpointManager:Scheduled | 1 | SWHSys1 Loop Setpoint Manager |
| RefBldgSmallOfficeNew2004_Chicago | SetpointManager:SingleZone:Reheat | 5 | SupAirTemp MngrCore_ZN |
| RefBldgSmallOfficeNew2004_Chicago | ZoneControl:Thermostat | 5 | Core_ZN Thermostat |
| RefBldgSmallOfficeNew2004_Chicago | ZoneHVAC:AirDistributionUnit | 5 | Core_ZN Direct Air ADU |
| RefBldgSmallOfficeNew2004_Chicago | ZoneHVAC:EquipmentConnections | 5 | Core_ZN |
| RefBldgSmallOfficeNew2004_Chicago | ZoneHVAC:EquipmentList | 5 | Core_ZN Equipment |
| 5ZoneAirCooled | AirLoopHVAC | 1 | VAV Sys 1 |
| 5ZoneAirCooled | AirLoopHVAC:ControllerList | 2 | VAV Sys 1 Controllers |
| 5ZoneAirCooled | AirLoopHVAC:OutdoorAirSystem | 1 | OA Sys 1 |
| 5ZoneAirCooled | AirLoopHVAC:OutdoorAirSystem:EquipmentList | 1 | OA Sys 1 Equipment |
| 5ZoneAirCooled | AirLoopHVAC:ReturnPath | 1 | ReturnAirPath1 |
| 5ZoneAirCooled | AirLoopHVAC:ReturnPlenum | 1 | Return-Plenum-1 |
| 5ZoneAirCooled | AirLoopHVAC:SupplyPath | 1 | Zone Supply Air Path 1 |
| 5ZoneAirCooled | AirLoopHVAC:ZoneSplitter | 1 | Zone Supply Air Splitter 1 |
| 5ZoneAirCooled | AirTerminal:SingleDuct:VAV:Reheat | 5 | SPACE1-1 VAV Reheat |
| 5ZoneAirCooled | Boiler:HotWater | 1 | Central Boiler |
| 5ZoneAirCooled | Chiller:Electric | 1 | Central Chiller |
| 5ZoneAirCooled | Coil:Cooling:Water | 2 | OA Cooling Coil 1 |
| 5ZoneAirCooled | Coil:Heating:Water | 7 | SPACE1-1 Zone Coil |
| 5ZoneAirCooled | Controller:OutdoorAir | 1 | OA Controller 1 |
| 5ZoneAirCooled | Controller:WaterCoil | 4 | OA HC Controller 1 |
| 5ZoneAirCooled | Fan:VariableVolume | 1 | Supply Fan 1 |
| 5ZoneAirCooled | PlantLoop | 2 | Hot Water Loop |
| 5ZoneAirCooled | Pump:VariableSpeed | 2 | HW Circ Pump |
| 5ZoneAirCooled | SetpointManager:MixedAir | 1 | Mixed Air Temp Manager 1 |
| 5ZoneAirCooled | SetpointManager:Scheduled | 7 | Supply Air Temp Manager 1 |
| 5ZoneAirCooled | ZoneControl:Thermostat | 5 | SPACE1-1 Control |
| 5ZoneAirCooled | ZoneHVAC:AirDistributionUnit | 5 | SPACE1-1 ATU |
| 5ZoneAirCooled | ZoneHVAC:EquipmentConnections | 5 | SPACE1-1 |
| 5ZoneAirCooled | ZoneHVAC:EquipmentList | 5 | SPACE1-1 Eq |
| RefBldgLargeOfficeNew2004_Chicago | AirLoopHVAC | 4 | VAV_1 |
| RefBldgLargeOfficeNew2004_Chicago | AirLoopHVAC:ControllerList | 8 | VAV_1_Controllers |
| RefBldgLargeOfficeNew2004_Chicago | AirLoopHVAC:OutdoorAirSystem | 4 | VAV_1_OA |
| RefBldgLargeOfficeNew2004_Chicago | AirLoopHVAC:OutdoorAirSystem:EquipmentList | 4 | VAV_1_OA_Equipment |
| RefBldgLargeOfficeNew2004_Chicago | AirLoopHVAC:ReturnPath | 4 | VAV_1 Return Air Path |
| RefBldgLargeOfficeNew2004_Chicago | AirLoopHVAC:ReturnPlenum | 3 | VAV_2 Return Plenum |
| RefBldgLargeOfficeNew2004_Chicago | AirLoopHVAC:SupplyPath | 4 | VAV_1 |
| RefBldgLargeOfficeNew2004_Chicago | AirLoopHVAC:ZoneMixer | 4 | VAV_1 Return Air Mixer |
| RefBldgLargeOfficeNew2004_Chicago | AirLoopHVAC:ZoneSplitter | 4 | VAV_1 Supply Air Splitter |
| RefBldgLargeOfficeNew2004_Chicago | AirTerminal:SingleDuct:VAV:Reheat | 16 | Basement VAV Box Component |
| RefBldgLargeOfficeNew2004_Chicago | Boiler:HotWater | 1 | HeatSys1 Boiler |
| RefBldgLargeOfficeNew2004_Chicago | Chiller:Electric:ReformulatedEIR | 2 | CoolSys1 Chiller 1 |
| RefBldgLargeOfficeNew2004_Chicago | Coil:Cooling:Water | 4 | VAV_3_CoolC |
| RefBldgLargeOfficeNew2004_Chicago | Coil:Heating:Water | 20 | Basement VAV Box Reheat Coil |
| RefBldgLargeOfficeNew2004_Chicago | Controller:OutdoorAir | 4 | VAV_1_OA_Controller |
| RefBldgLargeOfficeNew2004_Chicago | Controller:WaterCoil | 8 | VAV_1_CoolC_Controller |
| RefBldgLargeOfficeNew2004_Chicago | CoolingTower:SingleSpeed | 1 | TowerWaterSys CoolTower |
| RefBldgLargeOfficeNew2004_Chicago | Fan:VariableVolume | 4 | VAV_1_Fan |
| RefBldgLargeOfficeNew2004_Chicago | PlantLoop | 3 | CoolSys1 |
| RefBldgLargeOfficeNew2004_Chicago | Pump:ConstantSpeed | 1 | TowerWaterSys Pump |
| RefBldgLargeOfficeNew2004_Chicago | Pump:VariableSpeed | 3 | CoolSys1 Pump |
| RefBldgLargeOfficeNew2004_Chicago | SetpointManager:FollowOutdoorAirTemperature | 1 | MyCondenserControl |
| RefBldgLargeOfficeNew2004_Chicago | SetpointManager:MixedAir | 12 | VAV_1_CoolC SAT Manager |
| RefBldgLargeOfficeNew2004_Chicago | SetpointManager:Scheduled | 10 | VAV_1 SAT setpoint |
| RefBldgLargeOfficeNew2004_Chicago | ZoneControl:Thermostat | 16 | Basement Thermostat |
| RefBldgLargeOfficeNew2004_Chicago | ZoneHVAC:AirDistributionUnit | 16 | Basement VAV Box |
| RefBldgLargeOfficeNew2004_Chicago | ZoneHVAC:EquipmentConnections | 16 | Basement |
| RefBldgLargeOfficeNew2004_Chicago | ZoneHVAC:EquipmentList | 16 | Basement Equipment |
| CoolingTower_VariableSpeed | AirLoopHVAC | 1 | VAV Sys 1 |
| CoolingTower_VariableSpeed | AirLoopHVAC:ControllerList | 2 | VAV Sys 1 Controllers |
| CoolingTower_VariableSpeed | AirLoopHVAC:OutdoorAirSystem | 1 | OA Sys 1 |
| CoolingTower_VariableSpeed | AirLoopHVAC:OutdoorAirSystem:EquipmentList | 1 | OA Sys 1 Equipment |
| CoolingTower_VariableSpeed | AirLoopHVAC:ReturnPath | 1 | ReturnAirPath1 |
| CoolingTower_VariableSpeed | AirLoopHVAC:ReturnPlenum | 1 | Return-Plenum-1 |
| CoolingTower_VariableSpeed | AirLoopHVAC:SupplyPath | 1 | Zone Supply Air Path 1 |
| CoolingTower_VariableSpeed | AirLoopHVAC:ZoneSplitter | 1 | Zone Supply Air Splitter 1 |
| CoolingTower_VariableSpeed | AirTerminal:SingleDuct:VAV:Reheat | 5 | SPACE1-1 VAV Reheat |
| CoolingTower_VariableSpeed | Boiler:HotWater | 1 | Central Boiler |
| CoolingTower_VariableSpeed | Chiller:Electric | 1 | Central Chiller |
| CoolingTower_VariableSpeed | Coil:Cooling:Water:DetailedGeometry | 1 | Main Cooling Coil 1 |
| CoolingTower_VariableSpeed | Coil:Heating:Water | 6 | SPACE1-1 Zone Coil |
| CoolingTower_VariableSpeed | Controller:OutdoorAir | 1 | OA Controller 1 |
| CoolingTower_VariableSpeed | Controller:WaterCoil | 2 | Central Cooling Coil Contoller 1 |
| CoolingTower_VariableSpeed | CoolingTower:VariableSpeed | 2 | Central Tower |
| CoolingTower_VariableSpeed | Fan:VariableVolume | 1 | Supply Fan 1 |
| CoolingTower_VariableSpeed | PlantLoop | 2 | Hot Water Loop |
| CoolingTower_VariableSpeed | Pump:VariableSpeed | 3 | HW Circ Pump |
| CoolingTower_VariableSpeed | SetpointManager:MixedAir | 1 | Mixed Air Temp Manager 1 |
| CoolingTower_VariableSpeed | SetpointManager:Scheduled | 6 | Supply Air Temp Manager 1 |
| CoolingTower_VariableSpeed | SetpointManager:SingleZone:Humidity:Minimum | 1 | Zone Min Set Point Manager |
| CoolingTower_VariableSpeed | ZoneControl:Thermostat | 5 | SPACE1-1 Control |
| CoolingTower_VariableSpeed | ZoneHVAC:AirDistributionUnit | 5 | SPACE1-1 ATU |
| CoolingTower_VariableSpeed | ZoneHVAC:EquipmentConnections | 5 | SPACE1-1 |
| CoolingTower_VariableSpeed | ZoneHVAC:EquipmentList | 5 | SPACE1-1 Eq |
