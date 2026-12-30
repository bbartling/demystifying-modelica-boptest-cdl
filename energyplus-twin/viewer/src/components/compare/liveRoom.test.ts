import { createElement as h } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, test } from 'vitest';
import { modeTitle, Room, type Storage } from './LiveRoom';

const show = (s: Partial<Storage>) => renderToStaticMarkup(h(Room, { s: { level: 'ok', why: [], used_bytes: 12e6, free_bytes: 50e9, budget_bytes: 20e9, readings_taken: true, resume_when: null, ...s } }));

test('room is quiet when there is enough', () => {
  expect(show({})).toContain('use 12 MB of 20.0 GB; 50.0 GB are free');
  expect(show({})).not.toContain('role=');
});
test('a pause is an alert with its reason and its end', () => {
  const page = show({ level: 'paused', why: ['only 400 MB are free on the disk'], readings_taken: false, resume_when: 'more than 1100 MB are free' });
  for (const text of ['role="alert"', 'Live predictions are paused.</b> Only 400 MB', 'go on by themselves when more than 1100 MB are free', 'Readings are not stored now either', 'Nothing is deleted by itself']) expect(page).toContain(text);
  expect(show({ level: 'warning', why: ['4000 MB are free'] })).toContain('Room is getting short');
});
test('nothing is called live while it is paused', () => {
  expect(modeTitle('Live', true, true)).toBe('Paused: stored predictions, nothing new');
  expect(modeTitle('Live', true, false)).toBe('Live');
  expect(modeTitle('Replay', false, true)).toBe('Replay');
});
