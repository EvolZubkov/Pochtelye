import { describe, expect, it } from 'vitest';
import { BLOCK_SCHEMA, SECTION_LABELS } from '../../i18n/blockSchema';
import { withDefault, withToggled } from './blockProfile';

const block = { enabled: true, capabilities: [] as string[] };

describe('block profile', () => {
  it('keeps other defaults and removes the object when nothing is left', () => {
    const one = withDefault(block, 'size', 14);
    const two = withDefault(one, 'color', '#000000');

    expect(two.defaults).toEqual({ size: 14, color: '#000000' });
    expect(withDefault(two, 'size', undefined).defaults).toEqual({ color: '#000000' });
    expect(withDefault(one, 'size', undefined)).toEqual(block);
    expect(block).toEqual({ enabled: true, capabilities: [] });
  });

  it('removes an empty list of hidden settings but keeps empty capabilities', () => {
    const hidden = withToggled(block, 'hidden', 'logo');
    const capable = withToggled(block, 'capabilities', 'border');

    expect(hidden.hidden).toEqual(['logo']);
    expect(withToggled(hidden, 'hidden', 'logo')).toEqual(block);
    expect(withToggled(capable, 'capabilities', 'border')).toEqual(block);
  });

  it('names every setting that can be hidden', () => {
    for (const schema of Object.values(BLOCK_SCHEMA)) {
      for (const key of schema.hideable) {
        const named = schema.defaults.some((field) => field.key === key) || key in SECTION_LABELS;
        expect(named, key).toBe(true);
      }
    }
  });
});
