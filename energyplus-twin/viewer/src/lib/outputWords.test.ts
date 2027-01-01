import { describe, expect, it } from 'vitest';
// @ts-expect-error the build script is plain JavaScript
import { outputWords } from '../../scripts/build.mjs';

describe('the scan of a page that only watches', () => {
  it('passes only a call that lists the active commands', () => {
    for (const q of ["'", '"', '`']) expect(outputWords(`await json(await get(${q}/api/v2/command${q}),${q}command list${q})`)).toEqual([]);
  });
  it('finds the address in every other place, and the names of a write', () => {
    for (const text of ['const C="/api/v2/command";fetch(C,{method:"POST"})', 'fetch("/api/v2/command",{method:"POST"})', 'post("/api/v2/command"),"command list"', 'x.post("/api/v2/command"),"command list"',
      'fetch("/api/v2/command/write")', 'fetch("/api/v2/command")', 'a={commandId:1}', 'a={command_id:1}', '"/api/"+"v2/command"', 'WriteProperty']) expect(outputWords(text), text).not.toEqual([]);
  });
});
