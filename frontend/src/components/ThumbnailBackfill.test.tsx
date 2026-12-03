import { act, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ThumbnailBackfill } from './ThumbnailBackfill';

const reply = (id: string, saved: boolean) =>
  act(() => {
    window.dispatchEvent(
      new MessageEvent('message', {
        origin: window.location.origin,
        data: { type: 'pochtelye-thumbnail', id, saved },
      }),
    );
  });

describe('ThumbnailBackfill', () => {
  it('draws missing thumbnails one by one and then asks to reread the list', () => {
    const onSaved = vi.fn();
    render(<ThumbnailBackfill ids={['a', 'b']} onSaved={onSaved} />);
    const src = () => screen.getByTitle('thumbnail').getAttribute('src');

    expect(src()).toContain('thumbnail=a');
    reply('a', true);
    expect(src()).toContain('thumbnail=b');
    expect(onSaved).not.toHaveBeenCalled();
    reply('b', false);

    expect(screen.queryByTitle('thumbnail')).not.toBeInTheDocument();
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it('does nothing when every template has a thumbnail', () => {
    render(<ThumbnailBackfill ids={[]} onSaved={vi.fn()} />);

    expect(screen.queryByTitle('thumbnail')).not.toBeInTheDocument();
  });
});
