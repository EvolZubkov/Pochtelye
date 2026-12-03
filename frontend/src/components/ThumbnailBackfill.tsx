import { useEffect, useState } from 'react';
import { EDITOR_URLS } from './EditorFrame';

/** Если редактор не ответил, переходим к следующему шаблону. */
const TIMEOUT_MS = 30_000;

interface ThumbnailBackfillProps {
  /** Шаблоны без миниатюры, которые пользователь вправе менять. */
  ids: string[];
  /** Хотя бы одна миниатюра сохранена: список стоит перечитать. */
  onSaved: () => void;
}

/** Дорисовывает недостающие миниатюры по одной в скрытой рамке редактора (bridge.js). */
export function ThumbnailBackfill({ ids, onSaved }: ThumbnailBackfillProps) {
  const [tried, setTried] = useState<string[]>([]);
  const [saved, setSaved] = useState(false);
  const current = ids.find((id) => !tried.includes(id));

  useEffect(() => {
    if (!current) return undefined;
    const next = (ok: boolean) => {
      if (ok) setSaved(true);
      setTried((done) => [...done, current]);
    };
    const onMessage = (event: MessageEvent) => {
      const data = event.data as { type?: string; id?: string; saved?: boolean } | null;
      if (event.origin !== window.location.origin) return;
      if (data?.type === 'pochtelye-thumbnail' && data.id === current) next(Boolean(data.saved));
    };
    const timer = window.setTimeout(() => next(false), TIMEOUT_MS);
    window.addEventListener('message', onMessage);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('message', onMessage);
    };
  }, [current]);

  useEffect(() => {
    if (current || !saved) return;
    setSaved(false);
    onSaved();
    // onSaved новый на каждой отрисовке: перечитываем список один раз после очереди.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current, saved]);

  if (!current) return null;
  return (
    <iframe
      className="thumbnail-frame"
      src={`${EDITOR_URLS.editor}?${new URLSearchParams({ thumbnail: current })}`}
      title="thumbnail"
      aria-hidden
      tabIndex={-1}
    />
  );
}
