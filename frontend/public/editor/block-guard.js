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

    const MARKUP = /<[a-zA-Z!/?]/;
    const QUOTE = /["'`]/;
    const HANDLER = /(\bon[a-z]{3,}\s*)=/gi;
    const IGNORED_IN_SCHEME = /[\x00-\x20]/g;
    const SCRIPT_SCHEME = /^(javascript|vbscript):/i;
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

    function cleanText(value) {
        if (SCRIPT_SCHEME.test(value.slice(0, 100).replace(IGNORED_IN_SCHEME, ''))) return '';
        const safe = MARKUP.test(value) ? cleanMarkup(value) : value;
        // Знак «=» заменяется похожим: текст читается так же, обработчиком не становится.
        return QUOTE.test(safe) ? safe.replace(HANDLER, '$1＝') : safe;
    }

    /** Возвращает очищенное значение; объекты и массивы исправляет на месте. */
    function clean(value, key = '', depth = 0) {
        if (typeof value === 'string') {
            return key === 'id' ? value.replace(UNSAFE_ID, '') : cleanText(value);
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
