import { describe, expect, it } from 'vitest';
import { isEmail, parseRecipients } from './recipients';

describe('parseRecipients', () => {
  it('splits by lines, commas and semicolons, dropping blanks and repeats', () => {
    expect(parseRecipients(' A@rt.ru,\nb@rt.ru; a@rt.ru\n\n')).toEqual(['a@rt.ru', 'b@rt.ru']);
  });
});

describe('isEmail', () => {
  it.each([
    ['a@rt.ru', true],
    ['a@rt', false],
    ['не почта', false],
  ])('%s -> %s', (value, expected) => {
    expect(isEmail(value)).toBe(expected);
  });
});
