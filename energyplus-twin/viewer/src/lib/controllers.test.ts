import { describe, expect, it } from 'vitest';
import { NfController, TwinHostController } from './controllers';
import type { TwinServer } from './twinServer';

const command = { sp: { heat: 20, cool: 24 }, fan: 'on' as const };

describe('a run of another building', () => {
  const sent: unknown[] = [];
  const server = { create: async (b: unknown) => { sent.push(b); return { run_id: 'r' }; }, write: async (_: string, b: unknown) => { sent.push(b); } } as unknown as TwinServer;
  const host = new TwinHostController(server, 'energyplus_builtin', '', '');
  it('gets no setpoints of the house', async () => {
    await host.start('live', 'now', null);
    await host.control('r', 'live', null);
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ inputs: {}, fan_mode: 'auto' });
  });
  it('gets them when it is the house', async () => {
    await host.start('live', 'now', command);
    expect(sent.at(-1)).toMatchObject({ inputs: { heating_setpoint_c: 20, cooling_setpoint_c: 24, fan_override: 1 }, fan_mode: 'on' });
  });
  it('is refused by the thermostat of the house', async () => {
    await expect(new NfController('', '').start('live', 'now', null)).rejects.toThrow('bundled house only');
  });
});
