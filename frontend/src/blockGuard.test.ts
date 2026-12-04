import DOMPurify from 'dompurify';
import { describe, expect, it } from 'vitest';
import adminPage from '../public/editor/admin.html?raw';
import source from '../public/editor/block-guard.js?raw';
import userPage from '../public/editor/index.html?raw';

interface Guard {
  clean: <T>(value: T) => T;
}

type State = { blocks: unknown[] };

function load(purify: unknown = DOMPurify) {
  const page: { DOMPurify: unknown; BlockGuard?: Guard } = { DOMPurify: purify };
  const state: State = { blocks: [] };
  const user: State = { blocks: [] };
  new Function('window', 'AppState', 'UserAppState', source)(page, state, user);
  return { guard: page.BlockGuard as Guard, state, user };
}

const block = (settings: Record<string, unknown>, id: unknown = 1) => ({ id, settings });
const settingsOf = (state: State) => (state.blocks[0] as ReturnType<typeof block>).settings;

const PROBE = '<img src="x" onerror="alert(1)">';

describe('block guard', () => {
  it.each([
    PROBE,
    '<script>alert(1)</script>',
    '<svg><animate onbegin="alert(1)"/></svg>',
    '<iframe srcdoc="x"></iframe>',
    '<p onclick="alert(1)">a</p>',
    '<a href="javascript:alert(1)">a</a>',
    '<style>@import "x"</style>',
  ])('removes executable markup: %s', (payload) => {
    const { state } = load();

    state.blocks = [block({ content: `до${payload}` })];

    const cleaned = String(settingsOf(state).content).toLowerCase();
    expect(cleaned.startsWith('до')).toBe(true);
    ['<img', '<script', '<svg', '<iframe', '<style', 'onclick', 'javascript:'].forEach((bad) =>
      expect(cleaned).not.toContain(bad),
    );
  });

  it('cleans both editor states', () => {
    const { user } = load();

    user.blocks = [block({ name: PROBE })];

    expect(settingsOf(user).name).toBe('');
  });

  it('does not let text break out of an attribute or carry a script address', () => {
    const { state } = load();

    state.blocks = [block({ icon: 'x" onerror="alert(1)', url: ' java\tscript:alert(1)' })];

    expect(settingsOf(state).icon).not.toContain('onerror=');
    expect(settingsOf(state).url).toBe('');
  });

  it('strips code from ids, including nested ones', () => {
    const { state } = load();

    state.blocks = [{ id: '1);alert(1);(', columns: [{ id: 'a" x="', blocks: [] }] }];

    expect(state.blocks[0]).toEqual({ id: '1alert1', columns: [{ id: 'ax', blocks: [] }] });
  });

  it('keeps ordinary content and the identity of the array', () => {
    const { state } = load();
    const settings = {
      content:
        '<p data-bullet="•">Привет, <strong>мир</strong><br><a href="https://rt.ru/">ссылка</a></p>' +
        '<p data-bullet="num:1."><a href="mailto:a@rt.ru">почта</a></p>',
      title: 'Кнопка «Подробнее» и 2 меньше 3',
      icon: 'data:image/png;base64,AAAA',
      size: 14,
      empty: null,
    };
    const blocks = [block({ ...settings })];

    state.blocks = blocks;

    expect(state.blocks).toBe(blocks);
    expect(settingsOf(state)).toEqual(settings);
  });

  it('shows markup as text when the sanitizing library is missing', () => {
    const { guard } = load(null);

    const shown = guard.clean({ content: PROBE }).content;
    expect(shown.startsWith('&lt;')).toBe(true);
    expect(shown).not.toContain('<');
    expect(guard.clean(PROBE)).not.toContain('<');
  });

  it('stops at absurdly deep structures', () => {
    const { guard } = load();
    let value: unknown = PROBE;
    for (let level = 0; level < 100; level += 1) value = [value];

    expect(JSON.stringify(guard.clean(value))).not.toContain('onerror');
  });

  it.each([
    ['user editor', userPage, 'js/user/userApp.js'],
    ['builder', adminPage, 'js/state.js'],
  ])('is connected in the %s after the state it protects', (_, html, stateFile) => {
    const at = (needle: string) => html.indexOf(`<script src="${needle}`);

    expect(at('js/vendor/purify.min.js')).toBeGreaterThan(-1);
    expect(at('block-guard.js')).toBeGreaterThan(at('js/vendor/purify.min.js'));
    expect(at('block-guard.js')).toBeGreaterThan(at(stateFile));
  });
});

describe('block guard against split and encoded attacks', () => {
  /** Так значения склеивает редактор v2: прямо в атрибуты. */
  const render = (s: Record<string, unknown>) => {
    const host = document.createElement('div');
    host.innerHTML = `<img src="${s.renderedImage}" style="width:${s.renderedWidth}px" alt="${s.alt}"><a href="${s.url}">x</a>`;
    return host;
  };

  it('leaves no handler and no script address in the editor markup', () => {
    const { state } = load();

    state.blocks = [
      block({
        renderedImage: 'x" t=',
        renderedWidth: '1 onerror=window.PWNED(1) ',
        alt: 'x onerror=window.PWNED(2) ',
        url: '&#106;avascript:window.PWNED(3)',
      }),
    ];

    const host = render(settingsOf(state));
    const names = [...host.querySelectorAll('*')].flatMap((el) => el.getAttributeNames());
    expect(names.filter((name) => name.startsWith('on'))).toEqual([]);
    expect(host.querySelector('a')?.getAttribute('href')).toBe('');
  });

  it('keeps addresses with on-parameters and images as they are', () => {
    const { guard } = load();
    const kept = { url: 'https://rt.ru/?online=1', src: 'data:image/png;base64,AAAonAbc=' };

    expect(guard.clean({ ...kept })).toEqual(kept);
  });
});

describe('block guard against padding and decoded markup', () => {
  it.each([
    `${' '.repeat(400)}javascript:alert(1)`,
    `j${'\t'.repeat(400)}avascript:alert(1)`,
  ])('drops a script address padded past any window: %#', (value) => {
    const { guard } = load();

    expect(guard.clean({ url: value, clickUrl: value })).toEqual({ url: '', clickUrl: '' });
  });

  it.each([
    '&lt;img src<i></i>=x onerror<i></i>=window.PWNED=1&gt;',
    '&lt;img src=x onerror&#61;window.PWNED=1&gt;',
  ])('defangs entities that could become a tag again: %#', (value) => {
    const { guard } = load();

    const cleaned = guard.clean({ content: value, title: value });

    expect(cleaned.content).not.toContain('&lt;img');
    expect(cleaned.title).not.toContain('&lt;img');
    expect(guard.clean({ ...cleaned })).toEqual(cleaned);
  });
});
