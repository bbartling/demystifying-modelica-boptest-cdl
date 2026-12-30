import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { BuildingView } from '../components/BuildingView';
import { ScoreBadge } from '../components/ScoreBadge';
import { TwinServer } from './twinServer';
import { type Identity, sameModel, type Score, toneOf, viewOf } from './identity';

const score: Score = { status: 'changed', label: 'Inputs changed since the score', applies: false, reason: 'the weather file is not', scope: 'scope', text_matches_reference: true, inputs: { text: 'same', weather: 'changed', engine: 'same' }, changed_inputs: ['weather'], unknown_inputs: [] };
const house = { sha256: 'a', version_id: 'a', kind: 'active', weather_sha256: null, drawing: { kind: 'bundled_house', zones: ['ONE'], reason: '' }, score } as unknown as Identity;
const other = { ...house, sha256: 'b', drawing: { kind: null, zones: ['ZONE A', 'ZONE B'], reason: 'surfaces differ' } } as Identity;

describe('which view may show a model', () => {
  it('draws the house only for the house', () => {
    expect(viewOf(house, false)).toBe('house');
    expect(viewOf(other, false)).toBe('equipment');
  });
  it('never takes an unknown building for the house', () => {
    expect(viewOf(null, false)).toBe('waiting');
    expect(viewOf(null, true)).toBe('example');
  });
  it('drops the values of a run when another model is shown', () => {
    expect(sameModel('a', house)).toBe(true);
    expect(sameModel('a', other)).toBe(false);
    expect(sameModel(undefined, house)).toBe(false);
    expect(sameModel('a', null)).toBe(false);
  });
  it('counts zones, loads their shape and says that values are simulated', () => {
    const html = renderToStaticMarkup(createElement(BuildingView, { server: new TwinServer('http://a'), identity: other, run: null, sample: { zone_a_temp_c: 21.23456, x: null }, onEquipment: () => undefined }));
    expect(html).toContain('2 zones');
    expect(html).toContain('No value here was measured');
    expect(html).toContain('missing');
  });
});

describe('score badge', () => {
  it('is green only when the score applies', () => {
    expect(toneOf({ ...score, applies: true, status: 'reference' })).toBe('ok');
    for (const status of ['changed', 'claimed', 'unknown', 'none'] as const) expect(toneOf({ ...score, status, applies: null })).toBe('warn');
    expect(toneOf({ ...score, status: 'not_reproduced' })).toBe('bad');
    expect(toneOf(null)).toBe('warn');
  });
  it('says which input changed', () => {
    expect(renderToStaticMarkup(createElement(ScoreBadge, { score }))).toContain('weather file');
    expect(renderToStaticMarkup(createElement(ScoreBadge, { score, detail: true }))).toContain('scope');
  });
});
