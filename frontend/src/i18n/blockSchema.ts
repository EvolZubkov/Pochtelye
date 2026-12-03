/**
 * Что настраивается в профиле аудитории для каждого блока: значения по умолчанию, скрываемые
 * настройки и подключаемые возможности. Ключи и диапазоны повторяют редактор v2
 * (public/editor/js/admin/profilesAdmin.js): профиль читает именно он.
 */
export type FieldValue = string | number | boolean;

export interface FieldOption {
  value: FieldValue;
  label: string;
}

export type BlockField = { key: string; label: string } & (
  | { type: 'color' }
  | { type: 'range'; min: number; max: number; step?: number; unit: string }
  | { type: 'select'; options: FieldOption[] }
);

export interface BlockSchema {
  defaults: BlockField[];
  /** Ключи настроек, которые можно спрятать от пользователей. */
  hideable: string[];
  capabilities: string[];
}

const color = (key: string, label: string): BlockField => ({ key, label, type: 'color' });

const range = (
  key: string,
  label: string,
  min: number,
  max: number,
  unit = 'px',
  step = 1,
): BlockField => ({ key, label, type: 'range', min, max, unit, step });

const select = (key: string, label: string, options: FieldOption[]): BlockField => ({
  key,
  label,
  type: 'select',
  options,
});

const ALIGN: FieldOption[] = [
  { value: 'left', label: 'По левому краю' },
  { value: 'center', label: 'По центру' },
  { value: 'right', label: 'По правому краю' },
];
const FONTS: FieldOption[] = [
  { value: 'rt-regular', label: 'RT Regular' },
  { value: 'rt-medium', label: 'RT Medium' },
  { value: 'rt-bold', label: 'RT Bold' },
  { value: 'rt-light', label: 'RT Light' },
];

const align = (label = 'Выравнивание') => select('align', label, ALIGN);
const font = select('fontFamily', 'Шрифт', FONTS);
const fontSize = range('fontSize', 'Размер шрифта', 10, 24);
const lineHeight = range('lineHeight', 'Межстрочный интервал', 1, 2.5, '×', 0.1);

const FRAMED = ['background', 'border', 'clickable'];
const keysOf = (fields: BlockField[]) => fields.map((field) => field.key);

/** Обычный блок: все значения по умолчанию можно и спрятать. */
const plain = (defaults: BlockField[], capabilities = FRAMED): BlockSchema => ({
  defaults,
  hideable: keysOf(defaults),
  capabilities,
});

export const BLOCK_SCHEMA: Record<string, BlockSchema> = {
  banner: {
    defaults: [
      color('backgroundColor', 'Цвет фона'),
      color('leftBlockColor', 'Цвет левого блока'),
      range('bannerRadius', 'Скругление', 0, 32),
      select('rightImageMode', 'Формат картинки', [
        { value: 'mask', label: 'Маска' },
        { value: 'rounded', label: 'Прямоугольник' },
      ]),
      range('rightRoundedRadius', 'Скругление картинки', 0, 32),
      select('bannerHeight', 'Высота', [
        { value: 200, label: '200 px' },
        { value: 250, label: '250 px' },
      ]),
      range('titleFontSize', 'Шрифт: текст 1', 10, 64),
      range('extraFontSize', 'Шрифт: дополнительные тексты', 10, 64),
    ],
    hideable: ['bannerHeight', 'rightImageMode', 'colors', 'rightImage', 'logo', 'textElements'],
    capabilities: ['border', 'clickable'],
  },
  text: plain([fontSize, lineHeight, align(), color('color', 'Цвет текста'), font]),
  heading: plain([
    range('size', 'Размер', 14, 48),
    select('weight', 'Насыщенность', [
      { value: 300, label: 'Light 300' },
      { value: 400, label: 'Regular 400' },
      { value: 600, label: 'SemiBold 600' },
      { value: 700, label: 'Bold 700' },
    ]),
    align(),
    color('color', 'Цвет текста'),
    font,
  ]),
  button: plain([color('color', 'Цвет кнопки'), align('Положение')]),
  list: plain([
    fontSize,
    lineHeight,
    font,
    range('bulletSize', 'Размер маркера', 12, 40),
    range('bulletGap', 'Отступ маркера', 4, 32),
    range('itemSpacing', 'Отступ между строками', 0, 32),
  ]),
  expert: plain([
    color('bgColor', 'Цвет фона карточки'),
    select('variant', 'Вариант', [
      { value: 'full', label: 'Полный (фото и текст)' },
      { value: 'lite', label: 'Лайт (только фото)' },
    ]),
  ]),
  important: plain([
    color('borderColor', 'Цвет полосы'),
    color('textColor', 'Цвет текста'),
    fontSize,
    lineHeight,
    font,
  ]),
  divider: plain([
    select('fullWidth', 'Ширина', [
      { value: true, label: 'Во всю ширину письма' },
      { value: false, label: 'С отступами текста' },
    ]),
  ]),
  image: {
    defaults: [
      align(),
      range('borderRadiusAll', 'Скругление углов', 0, 48),
      select('aspectRatio', 'Соотношение сторон', [
        { value: 'original', label: 'Как у оригинала' },
        { value: '16:9', label: '16:9' },
        { value: '4:3', label: '4:3' },
        { value: '3:2', label: '3:2' },
        { value: '1:1', label: '1:1' },
      ]),
    ],
    hideable: ['align', 'borderRadiusAll', 'aspectRatio', 'presets'],
    capabilities: FRAMED,
  },
  spacer: plain([range('height', 'Высота', 4, 96)], ['background', 'border']),
  table: plain(
    [
      color('titleGradientStart', 'Градиент: начало'),
      color('titleGradientEnd', 'Градиент: конец'),
      color('containerBg', 'Фон карточки'),
      color('headerTextColor', 'Цвет текста шапки'),
      color('textColor', 'Цвет текста ячеек'),
      color('dividerColor', 'Цвет линий сетки'),
      color('linkColor', 'Цвет ссылок'),
      fontSize,
    ],
    [],
  ),
  canvas: {
    defaults: [range('height', 'Высота', 100, 600), color('bgColor', 'Цвет фона')],
    hideable: [],
    capabilities: [],
  },
};

/** Названия скрываемых разделов, у которых нет значения по умолчанию. */
export const SECTION_LABELS: Record<string, string> = {
  colors: 'Основные цвета',
  rightImage: 'Картинка справа',
  logo: 'Логотип',
  textElements: 'Тексты баннера',
  presets: 'Готовые изображения',
};
