/**
 * block-guard.js — очистка блоков от исполняемого кода внутри редактора.
 *
 * Редактор v2 вставляет значения блоков в разметку напрямую. Сервер очищает сохранённые
 * шаблоны (backend/app/block_sanitizer.py), а блоки из файла, черновика и прочих путей мимо
 * сервера чистятся здесь: при каждом присваивании AppState.blocks и UserAppState.blocks.
 * Правила должны совпадать с серверными.
 *
 * Значения исправляются на месте: редактор рассчитывает, что массив после присваивания
 * остаётся тем же самым объектом.
 *
 * Подключается после DOMPurify и после файлов, объявляющих состояние.
 */
(function () {
    'use strict';

    const ALLOWED_TAGS = ['a', 'b', 'br', 'em', 'i', 'li', 'ol', 'p', 's', 'span', 'strong', 'u', 'ul'];
    const ALLOWED_ATTR = ['href', 'data-bullet'];
    const ALLOWED_URI = /^(?:(?:https?|mailto|tel):|[^a-z]|[a-z+.-]+(?:[^a-z+.\-:]|$))/i;
    const MAX_DEPTH = 40;

    // Разметка разрешена только в полях с оформленным текстом.
    const RICH_KEYS = new Set(['content', 'text', 'items', 'rows', 'cells', 'description']);

    const MARKUP = /<[a-zA-Z!/?]/;
    const TAG_OR_QUOTE = /(<(?:[^<>"']|"[^"]*"|'[^']*')*>)|(["'`])/g;
    const HANDLER = /(\bon[a-z]{3,}\s*)(?:=|&#0*61;|&#x0*3d;|&equals;)/gi;
    const TAG_ENTITY = /&lt;(?=[a-zA-Z/!?])/gi;
    const IGNORED_IN_SCHEME = /[\x00-\x20]/g;
    const SCRIPT_SCHEME = /^(javascript|vbscript):|^data:(?!image\/)/i;
    const BASE64_IMAGE = /^data:image\/[\w.+-]+;base64,[A-Za-z0-9+/]*={0,2}$/;
    const PLAIN_URL = /^(?:https?|mailto|tel):[^\s"'`<>]*$/i;
    const QUOTE_ENTITIES = { '"': '&quot;', "'": '&#39;', '`': '&#96;' };
    const LOOKALIKES = { "'": '\u2019', '`': '\u2018', '<': '\u2039', '>': '\u203a' };
    const UNSAFE_ID = /[^\p{L}\p{N}_.-]/gu;

    function cleanMarkup(value) {
        // Без библиотеки разметка не пропускается вовсе.
        if (!window.DOMPurify) return value.replace(/</g, '&lt;');
        return window.DOMPurify.sanitize(value, {
            ALLOWED_TAGS,
            ALLOWED_ATTR,
            ALLOW_DATA_ATTR: false,
            ALLOW_ARIA_ATTR: false,
            ALLOWED_URI_REGEXP: ALLOWED_URI,
            // Маркер списка («•», «num:1.») не адрес: проверка адресов его бы удалила.
            ADD_URI_SAFE_ATTR: ['data-bullet'],
        });
    }

    /** Раскрывает HTML-сущности: так значение прочитает innerHTML. */
    function decode(value) {
        const parsed = new DOMParser().parseFromString(value.replace(/</g, '&lt;'), 'text/html');
        return parsed.documentElement.textContent || '';
    }

    function runsScript(value) {
        // Значение читается целиком: дописанные в начало пробелы и нули не сдвигают схему.
        return SCRIPT_SCHEME.test(decode(value).replace(IGNORED_IN_SCHEME, ''));
    }

    // Знак «=» заменяется похожим: текст читается так же, обработчиком не становится.
    const withoutHandlers = (value) => value.replace(HANDLER, '$1\uff1d');

    // «&lt;img» редактор мог бы превратить обратно в тег; невидимый знак после «<» не даёт.
    const defanged = (value) => value.replace(TAG_ENTITY, '&lt;\u200b');

    function richText(value) {
        return defanged(
            withoutHandlers(
                cleanMarkup(value).replace(TAG_OR_QUOTE, (match, tag) => tag || QUOTE_ENTITIES[match]),
            ),
        );
    }

    function typographic(value) {
        let opened = false;
        return value
            .replace(/"/g, () => {
                opened = !opened;
                return opened ? '\u201c' : '\u201d';
            })
            .replace(/['`<>]/g, (sign) => LOOKALIKES[sign]);
    }

    /** Все теги прочь: остаётся только текст. */
    function textOnly(value) {
        if (!window.DOMPurify) return value;
        return decode(window.DOMPurify.sanitize(value, { ALLOWED_TAGS: [], ALLOWED_ATTR: [] }));
    }

    function cleanText(value, key) {
        if (BASE64_IMAGE.test(value)) return value;
        if (runsScript(value)) return '';
        if (PLAIN_URL.test(value)) return value;
        const marked = MARKUP.test(value);
        if (marked && RICH_KEYS.has(key)) return richText(value);
        return defanged(withoutHandlers(typographic(marked ? textOnly(value) : value)));
    }

    /** Возвращает очищенное значение; объекты и массивы исправляет на месте. */
    function clean(value, key = '', depth = 0) {
        if (typeof value === 'string') {
            return key === 'id' ? value.replace(UNSAFE_ID, '') : cleanText(value, key);
        }
        if (value === null || typeof value !== 'object') return value;
        if (depth > MAX_DEPTH) return Array.isArray(value) ? [] : {};
        const isList = Array.isArray(value);
        Object.keys(value).forEach((name) => {
            const next = clean(value[name], isList ? key : name, depth + 1);
            if (next !== value[name]) value[name] = next;
        });
        return value;
    }

    /** Каждое присваивание state.blocks проходит очистку. */
    function protect(state) {
        let blocks = clean(state.blocks);
        Object.defineProperty(state, 'blocks', {
            configurable: true,
            enumerable: true,
            get: () => blocks,
            set: (next) => {
                blocks = clean(next);
            },
        });
    }

    window.BlockGuard = { clean, protect };

    /* global AppState, UserAppState */
    if (typeof AppState !== 'undefined') protect(AppState);
    if (typeof UserAppState !== 'undefined') protect(UserAppState);
})();
