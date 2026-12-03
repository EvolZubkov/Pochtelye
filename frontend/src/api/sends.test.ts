import { afterEach, describe, expect, it, vi } from 'vitest';
import { sendsApi } from './sends';

const reply = (data: unknown, meta: unknown = null) =>
  vi
    .spyOn(globalThis, 'fetch')
    .mockResolvedValue(new Response(JSON.stringify({ data, error: null, meta })));

const called = (spy: ReturnType<typeof reply>) => {
  const [path, init] = spy.mock.calls[0];
  return { path: String(path), method: init?.method, body: init?.body };
};

const counts = { queue: 1, sent: 0, failed: 0, canceled: 0 };

afterEach(() => vi.restoreAllMocks());

describe('sendsApi', () => {
  it('asks for a page of own sends and reads the counters', async () => {
    const spy = reply([], { total: 0, counts });

    const page = await sendsApi.list('failed', 2);

    expect(called(spy).path).toBe('/api/sends?tab=failed&page=2&limit=50');
    expect(page).toEqual({ items: [], total: 0, counts, senders: [] });
  });

  it('passes only the filled filters to the admin list', async () => {
    const senders = [{ id: 'u1', name: 'Анна' }];
    const spy = reply([], { total: 0, counts, senders });

    const page = await sendsApi.listAll('queue', 1, {
      senderId: 'u1',
      dateFrom: undefined,
      query: '',
    });

    expect(called(spy).path).toBe('/api/admin/sends?tab=queue&page=1&limit=50&senderId=u1');
    expect(page.senders).toEqual(senders);
  });

  it('reads one send', async () => {
    const spy = reply({ id: 'a b' });

    await sendsApi.get('a b');

    expect(called(spy).path).toBe('/api/sends/a%20b');
  });

  it.each([
    ['update', () => sendsApi.update('1', { subject: 'x' }), 'PATCH', '/api/sends/1'],
    ['cancel', () => sendsApi.cancel('1'), 'POST', '/api/sends/1/cancel'],
    ['retry', () => sendsApi.retry('1'), 'POST', '/api/sends/1/retry'],
  ])('sends %s', async (_, run, method, path) => {
    const spy = reply({});

    await run();

    expect(called(spy)).toMatchObject({ method, path });
  });
});
