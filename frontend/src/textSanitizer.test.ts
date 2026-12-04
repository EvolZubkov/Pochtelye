import DOMPurify from 'dompurify';
import { describe, expect, it } from 'vitest';
import guardSource from '../public/editor/block-guard.js?raw';
import source from '../public/editor/js/textSanitizer.js?raw';

interface Sanitizer {
  sanitize: (input: string, plain?: boolean) => string;
  render: (html: string, color?: string) => string;
  toPlainText: (html: string) => string;
  safeUrl: (value: unknown) => string;
  cleanTree: (html: string) => string;
}

const sanitizer = new Function(`${source}\nreturn TextSanitizer;`)() as Sanitizer;

/** Всё, что браузер сделает с готовым значением: разметка → элементы. */
function parsed(html: string) {
  const box = document.createElement('div');
  box.innerHTML = html;
  return box;
}

const dangerous = (html: string) => {
  const box = parsed(html);
  const tags = [...box.querySelectorAll('*')].map((el) => el.tagName.toLowerCase());
  const attrs = [...box.querySelectorAll('*')].flatMap((el) => [...el.attributes].map((a) => a.name));
  return { tags, attrs, onHandlers: attrs.filter((name) => name.startsWith('on')) };
};

const ALLOWED_TAGS = ['p', 'br', 'strong', 'b', 'em', 'i', 'u', 'a', 'span'];

/** Значение, которое сервер и охранник оставляют в блоке, пройдя тот же путь, что и в редакторе. */
function throughGuard(content: string): string {
  const page: { DOMPurify: unknown; BlockGuard?: { clean: <T>(v: T) => T } } = {
    DOMPurify,
  };
  new Function('window', 'AppState', 'UserAppState', guardSource)(page, { blocks: [] }, { blocks: [] });
  return (page.BlockGuard as { clean: <T>(v: T) => T }).clean(content);
}

const SPLIT = '&lt;img src<i></i>=x onerror<i></i>=window.PWNED=location.href&gt;';
const PLAIN = '&lt;img src=x onerror&#61;window.PWNED=1&gt;';

describe('text sanitizer: entities coming back as markup', () => {
  it.each([SPLIT, PLAIN, '&lt;script&gt;window.PWNED=1&lt;/script&gt;'])(
    'cannot become an element after the editor decodes it: %s',
    (stored) => {
      const kept = throughGuard(stored);

      const typed = sanitizer.toPlainText(kept);
      const stored2 = sanitizer.sanitize(typed, true);
      const drawn = sanitizer.render(sanitizer.sanitize(stored2, true));

      for (const html of [stored2, drawn]) {
        const { tags, onHandlers } = dangerous(html);
        expect(tags.filter((tag) => !ALLOWED_TAGS.includes(tag))).toEqual([]);
        expect(onHandlers).toEqual([]);
      }
    },
  );

  it('does not turn a decoded entity into a handler through the list or table path', () => {
    const typed = '<img src=x onerror=window.PWNED=1>';

    const { tags, onHandlers } = dangerous(sanitizer.sanitize(typed, true));

    expect(tags).not.toContain('img');
    expect(onHandlers).toEqual([]);
  });

  it('keeps entities of a literal ampersand text stable (no double decoding)', () => {
    const once = sanitizer.sanitize('a &amp;lt; b', true);

    expect(sanitizer.toPlainText(once)).toBe('a &lt; b');
  });

  it('renders markdown links without letting the address break the attribute', () => {
    const html = sanitizer.render('[x](https://a.ru/"onmouseover="alert(1))');

    expect(dangerous(html).onHandlers).toEqual([]);
  });
});

describe('text sanitizer: ordinary text keeps working', () => {
  it('builds paragraphs, bold, bullets and links', () => {
    const html = sanitizer.sanitize(
      'Привет, **мир**!\n\n• первый\n• второй\nhttps://a.ru/x?y=1&z=2 и test@rt.ru',
      true,
    );

    const box = parsed(html);
    expect(box.querySelector('strong')?.textContent).toBe('мир');
    expect(box.querySelectorAll('p[data-bullet]')).toHaveLength(2);
    const hrefs = [...box.querySelectorAll('a')].map((a) => a.getAttribute('href'));
    expect(hrefs).toEqual(['https://a.ru/x?y=1&z=2', 'mailto:test@rt.ru']);
  });

  it('shows a typed less-than sign as text', () => {
    const html = sanitizer.sanitize('если 2 < 3 и 5 > 4', true);

    expect(parsed(html).textContent).toBe('если 2 < 3 и 5 > 4');
  });
});

describe('text sanitizer: addresses', () => {
  it.each([
    'javascript:alert(1)',
    '  javascript:alert(1)',
    'java\tscript:alert(1)',
    '&#106;avascript:alert(1)',
    '&#x6A;avascript:alert(1)',
    `${' '.repeat(400)}javascript:alert(1)`,
    `j${'\t'.repeat(400)}avascript:alert(1)`,
    `&#${'0'.repeat(400)}106;avascript:alert(1)`,
    'data:text/html;base64,PHNjcmlwdD4=',
    'vbscript:msgbox(1)',
    'jar:file:///x',
    'x:y',
  ])('refuses %#', (address) => {
    expect(sanitizer.safeUrl(address)).toBe('#');
  });

  it.each([
    ['https://a.ru/p?x=1&y=2', 'https://a.ru/p?x=1&amp;y=2'],
    ['https://a.ru/p?x=1&amp;y=2', 'https://a.ru/p?x=1&amp;y=2'],
    ['mailto:a@rt.ru', 'mailto:a@rt.ru'],
    ['tel:+78005553535', 'tel:+78005553535'],
    ['/relative/path', '/relative/path'],
    ['#anchor', '#anchor'],
    ['a.ru/page', 'a.ru/page'],
  ])('keeps %s', (address, expected) => {
    expect(sanitizer.safeUrl(address)).toBe(expected);
  });

  it('cannot close the attribute', () => {
    const html = `<a href="${sanitizer.safeUrl('https://a.ru/"onmouseover="alert(1)')}">x</a>`;

    expect(dangerous(html).onHandlers).toEqual([]);
  });
});
