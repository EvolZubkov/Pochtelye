import { useState } from 'react';
import type { SendPage, TabCounts } from '../api/sends';
import { useAsync, useReload } from './useAsync';

export interface SendPageState<T extends SendPage> {
  /** Строки текущего запроса; null, пока они загружаются. */
  data: T | null;
  /** Последний полученный ответ: счётчики вкладок не мигают при переключении. */
  latest: T | null;
  counts: TabCounts | null;
  error: unknown;
  page: number;
  setPage: (page: number) => void;
  reload: () => void;
}

/** Страница списка отправок для запроса `key`. Опустевшая страница возвращает на первую. */
export function useSendPage<T extends SendPage>(
  key: string,
  load: (page: number) => Promise<T>,
): SendPageState<T> {
  const [version, reload] = useReload();
  const [position, setPosition] = useState({ key, page: 1 });
  // Новый запрос (вкладка, фильтр) начинается с первой страницы.
  const page = position.key === key ? position.page : 1;
  const setPage = (next: number) => setPosition({ key, page: next });
  const request = `${key}|${page}`;

  const state = useAsync(async () => {
    const result = await load(page);
    if (result.items.length === 0 && page > 1) setPage(1);
    return { request, result };
  }, [request, version]);

  const latest = state.status === 'ready' ? state.data.result : null;
  const current = state.status === 'ready' && state.data.request === request;

  return {
    data: current ? latest : null,
    latest,
    counts: latest?.counts ?? null,
    error: state.status === 'error' ? state.error : null,
    page,
    setPage,
    reload,
  };
}
