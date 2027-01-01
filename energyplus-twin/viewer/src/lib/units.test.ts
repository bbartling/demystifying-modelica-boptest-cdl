import { inUnit } from './units';
import { describe, expect, it } from 'vitest';
import { cFromRaw, isFahrenheitUnits, sensorUnit, toSi, Units } from './units';

describe('isFahrenheitUnits', () => {
  it('recognizes NF and BACnet Fahrenheit unit strings', () => {
    expect(isFahrenheitUnits('DEG_F')).toBe(true);
    expect(isFahrenheitUnits('deg-f')).toBe(true);
    expect(isFahrenheitUnits('FAHR')).toBe(true);
    expect(isFahrenheitUnits('degrees-fahrenheit')).toBe(true);
    expect(isFahrenheitUnits('DEG_C')).toBe(false);
    expect(isFahrenheitUnits(undefined)).toBe(false);
  });
});

describe('cFromRaw', () => {
  it('converts bench Fahrenheit to Celsius', () => {
    expect(cFromRaw(70.2, 'F')).toBeCloseTo(21.22, 1);
  });
});
describe('texts of the service', () => {
  it('changes temperatures and leaves differences alone', () => {
    expect(inUnit('starts below 19.5 °C, band 0.5 K', 'F')).toBe('starts below 67.1°F, band 0.5 K');
    expect(inUnit('-3 °C', 'F')).toBe('26.6°F');
    expect(inUnit('19.5 °C', 'C')).toBe('19.5 °C');
  });
});

describe('the unit of a field sensor', () => {
  it('is one for all who name it, whatever way it is written', () => {
    expect(sensorUnit('zone_temp', 'DEG_F', 'F', 'degrees-fahrenheit')).toBe('F');
    expect(toSi(68, sensorUnit('zone_temp', 'DEG_F', 'F', 'DEG_F'))).toBe(20);
    expect(sensorUnit('outdoor_temp', '°C')).toBe('C');
    expect(sensorUnit('zone_temp', undefined, 'degF', '')).toBe('F');
  });
  it('is refused when two do not agree, when nobody names it and when it is not known', () => {
    expect(() => sensorUnit('zone_temp', 'DEG_F', 'C', 'DEG_F')).toThrow(/the device says DEG_F.*the configuration says C/);
    expect(() => sensorUnit('zone_temp', 'DEG_C', 'F')).toThrow(/not clear/);
    expect(() => sensorUnit('outdoor_temp', '')).toThrow(/nobody names/);
    expect(() => sensorUnit('zone_temp', 'UNITS_UNKNOWN', undefined, 'UNITS_UNKNOWN')).toThrow(/nobody names/);
    expect(sensorUnit('zone_temp', 'NO_UNITS', 'F', 'NO_UNITS')).toBe('F');
    expect(() => sensorUnit('zone_temp', 'DELTA_DEGREES_FAHRENHEIT')).toThrow(/no known unit/);
    expect(() => sensorUnit('zone_temp', 'KELVIN')).toThrow(/no known unit/);
    expect(() => sensorUnit('duct', 'DEG_F', 'C')).toThrow(/not clear/);
  });
  it('leaves other quantities alone', () => {
    expect(sensorUnit('duct_pressure', 'PASCALS')).toBe('PASCALS');
    expect(sensorUnit('something')).toBe('');
  });
  it('knows a value that can be no reading', () => {
    expect(Units.valueProblem('zone_temp', 68)).toMatch(/outside -30 to 60/);
    expect(Units.valueProblem('zone_temp', 20)).toBe('');
    expect(Units.valueProblem('outdoor_temp', NaN)).toMatch(/no number/);
  });
});
