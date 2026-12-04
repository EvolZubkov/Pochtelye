import { afterEach, describe, expect, it, vi } from 'vitest';
import source from '../public/editor/bridge.js?raw';

interface EditorGlobals {
  UserAppState?: { currentScreen: string };
  checkAndRestoreDraft?: () => Promise<void>;
  openTemplate?: (id: string, type: string) => Promise<void>;
}

/** Выполняет мост на странице с заглушками редактора v2 и «запускает» редактор. */
async function startEditor(search: string, screenAfterDraft = 'start') {
  const openTemplate = vi.fn().mockResolvedValue(undefined);
  const draft = vi.fn().mockResolvedValue(undefined);
  const globals: EditorGlobals = {
    UserAppState: { currentScreen: screenAfterDraft },
    checkAndRestoreDraft: draft,
    openTemplate,
  };
  const listeners: (() => void)[] = [];
  const page = {
    ...globals,
    fetch: vi.fn(),
    location: { origin: 'http://app', search },
    addEventListener: (_: string, listener: () => void) => listeners.push(listener),
  };
  const document = { addEventListener: page.addEventListener };
  new Function('window', 'document', 'UserAppState', source)(page, document, globals.UserAppState);
  listeners.forEach((listener) => listener());
  await page.checkAndRestoreDraft?.();
  return { openTemplate, draft };
}

afterEach(() => vi.restoreAllMocks());

describe('editor bridge: opening a template from the address', () => {
  it('opens the requested template after the editor has started', async () => {
    const { openTemplate, draft } = await startEditor('?template=abc&type=personal');

    expect(draft).toHaveBeenCalled();
    expect(openTemplate).toHaveBeenCalledWith('abc', 'personal');
  });

  it('treats an unknown type as shared', async () => {
    const { openTemplate } = await startEditor('?template=abc&type=other');

    expect(openTemplate).toHaveBeenCalledWith('abc', 'shared');
  });

  it('does nothing without a template in the address', async () => {
    const { openTemplate } = await startEditor('');

    expect(openTemplate).not.toHaveBeenCalled();
  });

  it('keeps a draft the user chose to restore', async () => {
    const { openTemplate } = await startEditor('?template=abc', 'editor');

    expect(openTemplate).not.toHaveBeenCalled();
  });
});

/** Спрашивает у моста режим редактора на указанной странице под указанной ролью. */
async function editorMode(pathname: string, me: () => Response) {
  const nativeFetch = vi.fn(async () => me());
  const page = { fetch: nativeFetch, location: { origin: 'http://app', pathname, search: '' } };
  const document = { addEventListener: vi.fn() };
  new Function('window', 'document', source)(page, document);
  const response = await (page.fetch as typeof fetch)('/api/mode');
  return ((await response.json()) as { mode: string }).mode;
}

const meWith = (role: string) => () =>
  new Response(JSON.stringify({ data: { role }, error: null, meta: null }));

describe('editor bridge: administrator tools', () => {
  it('turns them on for an administrator in the builder', async () => {
    expect(await editorMode('/editor/admin.html', meWith('admin'))).toBe('admin');
  });

  it('keeps them off for the user role', async () => {
    expect(await editorMode('/editor/admin.html', meWith('user'))).toBe('user');
  });

  it.each(['editor', 'admin', 'superuser'])('turns them on for the %s role', async (role) => {
    expect(await editorMode('/editor/admin.html', meWith(role))).toBe('admin');
  });

  it('keeps them off in the letter editor', async () => {
    expect(await editorMode('/editor/index.html', meWith('admin'))).toBe('user');
  });

  it('keeps them off when the role is unknown', async () => {
    const failed = () => new Response('сбой', { status: 500 });

    expect(await editorMode('/editor/admin.html', failed)).toBe('user');
  });
});

describe('editor bridge: preview only', () => {
  it('shows the preview and leaves the draft alone', async () => {
    const previewTemplate = vi.fn().mockResolvedValue(undefined);
    const draft = vi.fn().mockResolvedValue(undefined);
    const listeners: (() => void)[] = [];
    const page = {
      checkAndRestoreDraft: draft,
      previewTemplate,
      fetch: vi.fn(),
      location: { origin: 'http://app', search: '?preview=abc&type=personal' },
    };
    const head = { appendChild: vi.fn() };
    const classes = { add: vi.fn() };
    const fakeDocument = {
      addEventListener: (_: string, listener: () => void) => listeners.push(listener),
      createElement: () => ({ textContent: '' }),
      head,
      documentElement: { classList: classes },
    };
    new Function('window', 'document', source)(page, fakeDocument);
    listeners.forEach((listener) => listener());
    await page.checkAndRestoreDraft();

    expect(previewTemplate).toHaveBeenCalledWith('abc', 'personal');
    expect(draft).not.toHaveBeenCalled();
    expect(classes.add).toHaveBeenCalledWith('preview-only');
    expect(head.appendChild).toHaveBeenCalledOnce();
  });
});

/** Открывает «Согласование» при заданном результате загрузки шаблона. */
async function startApproval(loadedId: string | undefined) {
  const approval = { id: 'q', templateId: 'tpl', status: 'pending', approverId: 'me' };
  const state: { currentTemplateRef?: { id: string } } = {};
  const answer = (data: unknown) => ({ ok: true, json: async () => ({ data }) });
  const start = vi.fn();
  const toast = { error: vi.fn() };
  const listeners: (() => void)[] = [];
  const parent = { location: { hash: '' } };
  const page = {
    parent,
    fetch: vi.fn(async (path: string) => answer(path === '/api/me' ? { id: 'me' } : approval)),
    location: { origin: 'http://app', search: '?approval=q' },
    addEventListener: (_: string, listener: () => void) => listeners.push(listener),
    // Как настоящий openTemplate: ошибку загрузки гасит сам и ничего не открывает.
    openTemplate: vi.fn(async () => {
      if (loadedId) state.currentTemplateRef = { id: loadedId };
    }),
    ApprovalPanel: { start },
    checkAndRestoreDraft: async () => undefined,
  };
  const document = {
    addEventListener: page.addEventListener,
    getElementById: () => null,
    documentElement: { setAttribute: () => undefined },
  };
  new Function('window', 'document', 'UserAppState', 'Toast', source)(page, document, state, toast);
  listeners.forEach((listener) => listener());
  await page.checkAndRestoreDraft();
  return { start, toast, parent };
}

describe('editor bridge: opening an approval', () => {
  it('shows the panel once the template is on the canvas', async () => {
    const { start } = await startApproval('tpl');

    expect(start).toHaveBeenCalled();
  });

  it('goes back without the panel when the template did not load', async () => {
    const { start, toast, parent } = await startApproval(undefined);

    expect(start).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalled();
    expect(parent.location.hash).toBe('#/approvals');
  });
});
