/**
 * bridge.js — адаптер между редактором v2 и API Почтелья v3.
 *
 * Редактор v2 написан под Flask-эндпоинты (/api/templates/list, /api/config, ...).
 * Вместо переписывания его кода мы перехватываем fetch и переводим вызовы:
 *   - шаблоны            → REST API v3 (/api/templates), envelope {data, error, meta};
 *   - конфиг и профиль   → /api/editor/*;
 *   - отправка, учётные данные, массовая рассылка, ресурсы пользователя
 *                         → «недоступно», пока не будут перенесены в v3;
 *   - heartbeat, jslog   → локальные заглушки без сети;
 *   - mode               → «admin» в конструкторе для администратора.
 *
 * Загружается первым скриптом страницы. По мере переноса блоков на React
 * ненужные ветки удаляются.
 */
(function () {
    'use strict';

    const nativeFetch = window.fetch.bind(window);

    // Редактор в визуале приложения: тема всегда светлая, а токены и шрифт кита берутся из
    // стилей страницы, в которую он встроен (ou-theme.css сопоставляет их переменным редактора).
    try {
        localStorage.setItem('email-builder-theme', 'light');
    } catch (_) {
        /* хранилище недоступно: редактор сам выберет тему */
    }

    function adoptHostStyles() {
        if (window.parent === window) return;
        try {
            const links = window.parent.document.querySelectorAll('link[rel="stylesheet"]');
            links.forEach((link) => {
                const copy = document.createElement('link');
                copy.rel = 'stylesheet';
                copy.href = link.href;
                document.head.prepend(copy);
            });
        } catch (_) {
            /* страница из другого источника: остаются запасные значения ou-theme.css */
        }
    }
    adoptHostStyles();

    const PREVIEW_VERSION = 2;
    const PAGE_LIMIT = 200;
    const MAX_PAGES = 50;
    const CATEGORIES_KEY = 'pochtelye-extra-categories';
    const UNAVAILABLE = 'Недоступно в этой версии';

    const UNAVAILABLE_PREFIXES = [
        '/api/credentials',
        '/api/send',
        '/api/bulk',
        '/api/recipients',
        '/api/scheduled',
        '/api/app-settings',
        '/api/config/export',
        '/api/user-resources',
        '/api/shared-resources',
        '/api/admin',
        '/api/open-url',
        '/api/open-log',
        '/api/update-',
    ];

    function json(body, status = 200, headers = {}) {
        return new Response(JSON.stringify(body), {
            status,
            headers: { 'Content-Type': 'application/json', ...headers },
        });
    }

    function failure(message, status) {
        return json({ success: false, error: message }, status);
    }

    async function v3(path, init) {
        const response = await nativeFetch(path, {
            ...init,
            headers: { Accept: 'application/json', ...(init && init.headers) },
        });
        let body = null;
        try {
            body = await response.json();
        } catch (_) {
            /* тело не JSON — обработаем как сбой ниже */
        }
        return { response, body };
    }

    function errorMessage(result) {
        return (result.body && result.body.error && result.body.error.message) || 'Ошибка сервера';
    }

    // Версия (updatedAt) каждого шаблона, которую видел редактор: правка уходит только поверх неё,
    // чтобы сохранение не затёрло то, что успел изменить другой человек.
    const knownVersions = new Map();

    function toLegacy(t) {
        if (t.updatedAt) knownVersions.set(t.id, t.updatedAt);
        return {
            id: t.id,
            name: t.name,
            category: t.category || '',
            preview: t.preview || null,
            previewVersion: t.preview ? PREVIEW_VERSION : null,
            created: t.createdAt,
            updated: t.updatedAt,
            author: t.ownerSub,
            type: t.scope,
            isPreset: false,
            ...(t.blocks ? { blocks: t.blocks } : {}),
        };
    }

    async function listAll() {
        const items = [];
        for (let page = 1; page <= MAX_PAGES; page += 1) {
            const { response, body } = await v3(`/api/templates?limit=${PAGE_LIMIT}&page=${page}`);
            if (!response.ok || !body || !body.data) throw new Error(errorMessage({ body }));
            items.push(...body.data);
            if (items.length >= (body.meta ? body.meta.total : 0) || body.data.length === 0) break;
        }
        return items;
    }

    function storedCategories() {
        try {
            return JSON.parse(localStorage.getItem(CATEGORIES_KEY) || '[]');
        } catch (_) {
            return [];
        }
    }

    // В v2 режим задавал сервер. Здесь конструктор — это admin.html, а инструменты
    // администратора в нём (удалить, перенести общий шаблон) включает роль из /api/me.
    // Настоящее право на действие всё равно проверяет API.
    async function editorMode() {
        if (!String(window.location.pathname).endsWith('/admin.html')) return 'user';
        const { response, body } = await v3('/api/me');
        const role = response.ok && body && body.data ? body.data.role : null;
        const isAdmin = Boolean(role) && role !== 'user';
        return isAdmin ? 'admin' : 'user';
    }


    // --- Почта: письма, встречи, подсказки ---------------------------------------------------
    // Пароль хранит страница приложения (React), здесь он живёт только на время запроса.
    const NOT_CONFIGURED = 'Подключение к почте не настроено. Откройте раздел «Настройки».';
    const MAIL_MESSAGES = {
        mail_auth_failed: 'Неверный логин или пароль. Обновите их в разделе «Настройки».',
        mail_unreachable: 'Почтовый сервер недоступен. Проверьте сеть и повторите.',
        mail_certificate: 'Сертификат почтового сервера не прошёл проверку.',
        mail_mailbox_not_found: 'Ящик не найден. Проверьте адрес в разделе «Настройки».',
        mail_access_denied: 'Нет прав на этот ящик.',
        mail_recipient_not_found: 'Получатель не найден в адресной книге. Укажите адрес целиком.',
        mail_server_not_allowed: 'Этот сервер почты не разрешён.',
        too_many_attempts: 'Слишком много неверных паролей. Подождите 15 минут.',
        mail_login_mismatch: 'К вашему профилю привязан другой логин почты. Если логин изменился, обратитесь к администратору.',
        mail_busy: 'Предыдущие действия с почтой ещё выполняются. Повторите через несколько секунд.',
        mail_failed: 'Не удалось отправить. Повторите позже.',
        mail_meeting_bcc: 'У приглашения на встречу нет скрытой копии: перенесите эти адреса в «Кому» или уберите.',
        mail_scheduled_gone: 'Письма уже нет в «Исходящих»: оно ушло или удалено в почте.',
        not_scheduled: 'Письмо уже не ждёт отправки.',
        send_not_found: 'Отправка не найдена.',
        mail_too_close: 'До отправки меньше 2 минут: письмо уже не изменить.',
        mail_replace_failed: 'Не удалось заменить письмо: прежнее осталось без изменений. Обновите список.',
        mail_replace_unsent: 'Прежнее письмо отменено, а новое отправить не удалось. Оно сохранено в «Черновиках» почты: отправьте его оттуда.',
        mail_unsupported_attachment: 'В письме есть вложенное письмо или элемент Outlook: измените его в самом Outlook.',
        source_not_found: 'Блоки этого письма не сохранены: изменить текст нельзя, можно изменить тему, получателей и время.',
    };

    async function mailConnection() {
        const hook = window.parent && window.parent !== window ? window.parent.pochtelyeMail : null;
        return hook ? hook.connection() : null;
    }

    function mailMessage(result) {
        const code = result.body && result.body.error && result.body.error.code;
        return MAIL_MESSAGES[code] || errorMessage(result);
    }

    function mailFailure(result) {
        // Статус 401 редактор v2 понимает как «открыть свои настройки», здесь их нет.
        const status = result.response.status === 401 ? 400 : result.response.status;
        return failure(mailMessage(result), status);
    }

    function connectionOf(connection) {
        const { server, login, password, email } = connection;
        return { server, login, password, email };
    }

    function messageBody(connection, data) {
        const fromAddress = data.from_email && data.from_email !== connection.email ? data.from_email : null;
        return {
            connection: connectionOf(connection),
            fromAddress,
            subject: data.subject || '',
            to: data.to || [],
            cc: data.cc || [],
            bcc: data.bcc || [],
            htmlBody: data.html_body || '',
            attachments: (data.attachments || []).map((a) => ({
                name: a.name,
                content: a.content,
                mimeType: a.mime_type || 'application/octet-stream',
            })),
            utcOffset: Number.isFinite(data.timezone) ? data.timezone : 3,
        };
    }

    async function sendMail(path, build, data, success) {
        const connection = await mailConnection();
        if (!connection) return failure(NOT_CONFIGURED, 400);
        const result = await v3(path, jsonRequest('POST', build(connection, data)));
        if (!result.response.ok) return mailFailure(result);
        return json({ success: true, ...success(result.body.data) });
    }

    const mailHandlers = {
        'GET /api/credentials/status': async () => {
            const connection = await mailConnection();
            if (!connection) return json({ exists: false, username: null, server: null });
            return json({
                exists: true,
                server: connection.server,
                username: connection.login,
                from_email: connection.email,
                default_senders: connection.fromAddresses || [],
                has_password: true,
            });
        },

        'POST /api/send/email': (url, data) =>
            sendMail(
                '/api/mail/letters',
                (connection, d) => ({
                    ...messageBody(connection, d),
                    sendAt: d.send_at || null,
                    importance: d.importance || 'normal',
                    readReceipt: Boolean(d.read_receipt),
                    source: d.source || null,
                }),
                data,
                (sent) => ({
                    message: sent.sourceSaved === false
                        ? `Письмо запланировано, но исходник не сохранён (${sent.sourceError}): изменить его потом нельзя`
                        : data.send_at
                        ? 'Письмо запланировано'
                        : sent.copySaved === false
                          ? 'Письмо отправлено (копия в «Отправленных» не сохранена)'
                          : 'Письмо отправлено',
                }),
            ),

        'POST /api/send/meeting': (url, data) =>
            sendMail(
                '/api/mail/meetings',
                (connection, d) => ({
                    ...messageBody(connection, d),
                    location: d.location || '',
                    start: d.start_dt,
                    end: d.end_dt,
                }),
                data,
                () => ({}),
            ),

        'GET /api/recipients/suggest': async (url) => {
            const connection = await mailConnection();
            if (!connection) return failure(NOT_CONFIGURED, 400);
            const query = url.searchParams.get('q') || '';
            const result = await v3(
                '/api/mail/suggest',
                jsonRequest('POST', { connection: connectionOf(connection), query }),
            );
            if (!result.response.ok) return mailFailure(result);
            return json({ success: true, suggestions: result.body.data });
        },
    };


    // --- Панель «Запланированные письма» ------------------------------------------------------
    // Список читается из «Исходящих» ящика автора, пароль берётся из страницы приложения.
    function recipients(value) {
        if (Array.isArray(value)) return value;
        return String(value || '').split(/[;,\n]/).map((part) => part.trim()).filter(Boolean);
    }

    function toPanelRow(row) {
        return {
            id: row.id,
            subject: row.subject,
            to: row.to,
            cc: row.cc,
            bcc: row.bcc,
            send_at: row.sendAt,
            has_attachments: row.hasAttachments,
            waiting: row.waiting,
            schedule_id: row.scheduleId,
            editable: row.editable,
            campaign_id: null,
        };
    }

    async function panelCall(action, fields, success) {
        const connection = await mailConnection();
        if (!connection) return failure(NOT_CONFIGURED, 400);
        const mailbox = fields.mailbox || null;
        const result = await v3(
            `/api/mail/scheduled/${action}`,
            jsonRequest('POST', { ...fields, mailbox, connection: connectionOf(connection) }),
        );
        if (!result.response.ok) return mailFailure(result);
        return json({ success: true, ...success(result.body.data) });
    }

    const scheduledHandlers = {
        // В v3 панель доступна всем авторам: прятать её за Ctrl+Alt+E не нужно.
        'GET /api/scheduled/state': () => json({ success: true, unlocked: true }),
        'POST /api/scheduled/state': () => json({ success: true, unlocked: true }),

        'GET /api/scheduled/mailboxes': async () => {
            const connection = await mailConnection();
            const boxes = connection ? [connection.email, ...(connection.fromAddresses || [])] : [];
            return json({ success: true, mailboxes: Array.from(new Set(boxes)) });
        },

        'GET /api/scheduled/list': (url) =>
            panelCall('list', { mailbox: url.searchParams.get('from_email') }, (rows) => ({
                items: rows.map(toPanelRow),
                campaigns: {},
            })),

        'POST /api/scheduled/cancel': (url, d) =>
            panelCall('cancel', { id: d.id, scheduleId: d.schedule_id, mailbox: d.from_email }, () => ({})),

        'POST /api/scheduled/update': (url, d) =>
            panelCall(
                'update',
                {
                    id: d.id,
                    scheduleId: d.schedule_id,
                    mailbox: d.from_email,
                    subject: d.subject,
                    to: recipients(d.to),
                    cc: recipients(d.cc),
                    bcc: recipients(d.bcc),
                    sendAt: d.send_at,
                    utcOffset: Number.isFinite(d.timezone) ? d.timezone : 3,
                },
                () => ({}),
            ),

        'GET /api/scheduled/source': (url) =>
            panelCall(
                'source',
                { scheduleId: url.searchParams.get('schedule_id'), mailbox: url.searchParams.get('from_email') },
                (source) => ({ letter: source }),
            ),

        'POST /api/scheduled/body': (url, d) =>
            panelCall(
                'body',
                {
                    scheduleId: d.schedule_id,
                    mailbox: d.from_email,
                    htmlBody: d.html_body,
                    blocks: d.blocks,
                    comment: d.comment || '',
                    review: Boolean(d.review),
                    attachments: (d.attachments || []).map((a) => ({
                        name: a.name,
                        content: a.content,
                        mimeType: a.mime_type || 'application/octet-stream',
                    })),
                },
                () => ({}),
            ),
    };

    const handlers = {
        ...mailHandlers,
        ...scheduledHandlers,
        'GET /api/templates/list': async () => {
            const all = (await listAll()).map(toLegacy);
            return json({
                success: true,
                templates: {
                    shared: all.filter((t) => t.type === 'shared'),
                    personal: all.filter((t) => t.type === 'personal'),
                },
            });
        },

        'GET /api/templates/load': async (url) => {
            const id = url.searchParams.get('id');
            const result = await v3(`/api/templates/${encodeURIComponent(id)}`);
            if (result.response.status === 404) return failure('Шаблон не найден', 404);
            if (!result.response.ok) return failure(errorMessage(result), result.response.status);
            return json({ success: true, template: toLegacy(result.body.data) });
        },

        'POST /api/templates/save': async (url, data) => {
            const preview = data.preview || (await makeThumbnail(data.blocks));
            const payload = {
                name: (data.name || '').trim(),
                category: data.category || '',
                scope: data.type === 'shared' ? 'shared' : 'personal',
                blocks: data.blocks || [],
                preview,
            };
            const result = await v3('/api/templates', jsonRequest('POST', payload));
            if (!result.response.ok) return failure(errorMessage(result), result.response.status);
            return json({ success: true, id: result.body.data.id });
        },

        'PUT /api/templates/update': async (url, data) => {
            const changes = { blocks: data.blocks };
            const preview = data.preview || (await makeThumbnail(data.blocks));
            if (preview) changes.preview = preview;
            return patchTemplate(data.id, changes);
        },

        'PATCH /api/templates/preview': (url, data) => patchTemplate(data.id, { preview: data.preview }),

        'PUT /api/templates/rename': (url, data) => patchTemplate(data.id, { name: (data.newName || '').trim() }),

        // Права проверяет сервер v3: чужой или скрытый шаблон перенести нельзя.
        'PUT /api/templates/move': (url, data) =>
            patchTemplate(data.id, { category: (data.category || '').trim() }),

        'DELETE /api/templates/delete': async (url) => {
            const id = url.searchParams.get('id');
            const result = await v3(`/api/templates/${encodeURIComponent(id)}`, { method: 'DELETE' });
            if (!result.response.ok) return failure(errorMessage(result), result.response.status);
            return json({ success: true });
        },

        'GET /api/templates/categories': async () => {
            const fromTemplates = (await listAll()).map((t) => t.category).filter(Boolean);
            const categories = Array.from(new Set([...fromTemplates, ...storedCategories()])).sort();
            return json({ success: true, categories });
        },

        'POST /api/templates/categories': async (url, data) => {
            const name = (data.name || '').trim();
            if (!name) return failure('Название категории не указано', 400);
            const categories = Array.from(new Set([...storedCategories(), name])).sort();
            try {
                localStorage.setItem(CATEGORIES_KEY, JSON.stringify(categories));
            } catch (_) {
                /* хранилище недоступно: категория появится после сохранения шаблона */
            }
            return json({ success: true, categories });
        },

        'GET /api/config': async () => {
            const result = await v3('/api/editor/config');
            if (!result.response.ok) return failure(errorMessage(result), result.response.status);
            return json({ success: true, config: result.body.data });
        },

        'GET /api/profile': async () => {
            const result = await v3('/api/editor/profile');
            if (!result.response.ok) return failure(errorMessage(result), result.response.status);
            return json({ success: true, profile: result.body.data });
        },

        'GET /api/mode': async () => json({ success: true, mode: await editorMode(), can_switch: false }),
        'POST /api/mode': () => json({ success: true, mode: 'user' }),
        'POST /api/heartbeat': () => json({ success: true }),
        'POST /api/jslog': () => json({ success: true }),
        // Плашку версии v2 не показываем: номер v2 в v3 вводил бы в заблуждение.
        'GET /api/version': () => failure('Недоступно в этой версии', 404),
    };

    function jsonRequest(method, payload) {
        return {
            method,
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        };
    }

    async function patchTemplate(id, changes) {
        const expected = knownVersions.get(id);
        const payload = expected ? { ...changes, expectedUpdatedAt: expected } : changes;
        const result = await v3(`/api/templates/${encodeURIComponent(id)}`, jsonRequest('PATCH', payload));
        if (!result.response.ok) return failure(errorMessage(result), result.response.status);
        if (result.body.data && result.body.data.updatedAt) knownVersions.set(id, result.body.data.updatedAt);
        return json({ success: true });
    }

    async function readJsonBody(init) {
        if (!init || typeof init.body !== 'string') return {};
        try {
            return JSON.parse(init.body);
        } catch (_) {
            return {};
        }
    }

    // Режим «только предпросмотр» для раздела «Шаблоны»: на странице видно одно окно с письмом.
    const PREVIEW_STYLE = `
        .preview-only body * { visibility: hidden; }
        .preview-only #template-preview-modal, .preview-only #template-preview-modal * { visibility: visible; }
        .preview-only #template-preview-modal .modal-content {
            position: fixed; inset: 0; width: 100%; max-width: none; height: 100%; max-height: none;
            margin: 0; border: 0; border-radius: 0;
        }
        .preview-only #template-preview-modal .modal-header,
        .preview-only #template-preview-modal .modal-footer { display: none; }
    `;

    function showPreviewOnly() {
        const style = document.createElement('style');
        style.textContent = PREVIEW_STYLE;
        document.head.appendChild(style);
        document.documentElement.classList.add('preview-only');
    }

    // Предпросмотр открывается по адресу editor/index.html?preview=<id>&type=…
    // Открытие шаблона по адресу editor/index.html?template=<id>&type=shared|personal.
    // initUserApp вызывает checkAndRestoreDraft последним шагом запуска: оборачиваем его,
    // чтобы открыть шаблон, когда редактор уже готов. Восстановленный черновик не затираем.
    // Правка текста отложенного письма: блоки берутся из исходника в ящике автора,
    // а после сохранения или отмены автор возвращается в «Мои отправки».
    function backToSends() {
        window.parent.location.hash = '#/sends';
    }

    async function openScheduledText(jobId) {
        const connection = await mailConnection();
        if (!connection) {
            Toast.error(NOT_CONFIGURED);
            return backToSends();
        }
        const credentials = { connection: connectionOf(connection) };
        const path = `/api/mail/sends/${encodeURIComponent(jobId)}`;
        const row = await v3(`${path}/scheduled`, jsonRequest('POST', credentials));
        if (!row.response.ok) {
            Toast.error(mailMessage(row));
            return backToSends();
        }
        const letter = row.body.data;
        const source = await v3(
            '/api/mail/scheduled/source',
            jsonRequest('POST', { ...credentials, scheduleId: jobId, mailbox: letter.mailbox }),
        );
        if (!source.response.ok) {
            Toast.error(mailMessage(source));
            return backToSends();
        }
        const item = { subject: letter.subject, send_at: letter.sendAt, schedule_id: jobId };
        return ScheduledBodyEditor.start(item, source.body.data, letter.mailbox, { onDone: backToSends });
    }

    // Согласование: письмо открывается с панелью замечаний. Черновик не восстанавливаем,
    // иначе вместо проверяемого письма показался бы свой.
    function backToApprovals() {
        window.parent.location.hash = '#/approvals';
    }

    async function openApproval(approvalId, focus) {
        const found = await v3(`/api/approvals/${encodeURIComponent(approvalId)}`);
        const me = await v3('/api/me');
        if (!found.response.ok || !me.response.ok) {
            Toast.error(errorMessage(found));
            return backToApprovals();
        }
        const approval = found.body.data;
        await window.openTemplate(approval.templateId, 'personal');
        // openTemplate сам гасит ошибки: без этой проверки панель сохранила бы в шаблон пустой холст.
        if (UserAppState.currentTemplateRef?.id !== approval.templateId) {
            Toast.error('Не удалось открыть шаблон на согласовании');
            return backToApprovals();
        }
        const reviewer = approval.status === 'pending' && approval.approverId === me.body.data.id;
        window.ApprovalPanel.start(approval, reviewer, backToApprovals, {
            author: approval.requesterId === me.body.data.id,
            focus,
        });
        return undefined;
    }

    function openRequestedTemplate() {
        const params = new URLSearchParams(window.location.search);
        const id = params.get('template');
        const previewId = params.get('preview');
        const textId = params.get('text');
        const approvalId = params.get('approval');
        const thumbnailId = params.get('thumbnail');
        const restoreDraft = window.checkAndRestoreDraft;
        if ((!id && !previewId && !textId && !approvalId && !thumbnailId) || typeof restoreDraft !== 'function') return;
        if (thumbnailId) {
            window.checkAndRestoreDraft = () => backfillThumbnail(thumbnailId);
            return;
        }
        if (approvalId) {
            const note = params.get('note');
            window.checkAndRestoreDraft = () => openApproval(approvalId, note === null ? null : Number(note));
            return;
        }
        if (textId) {
            // Из «Моих отправок»: правка текста отложенного письма, без стартового экрана.
            window.checkAndRestoreDraft = () => openScheduledText(textId);
            return;
        }
        const type = params.get('type') === 'personal' ? 'personal' : 'shared';
        if (previewId) {
            showPreviewOnly();
            // Черновик не восстанавливаем: вопрос о нём закрыл бы письмо.
            window.checkAndRestoreDraft = () => window.previewTemplate(previewId, type);
            return;
        }
        window.checkAndRestoreDraft = async function () {
            await restoreDraft();
            if (UserAppState.currentScreen !== 'editor') await window.openTemplate(id, type);
        };
    }

    // Стартовый экран редактора v2 — вторая галерея шаблонов. В v3 шаблон выбирают на странице
    // «Шаблоны», поэтому возврат «к шаблонам» ведёт туда.
    function useTemplatesPage() {
        const original = window.switchScreen;
        if (typeof original !== 'function') return;
        window.switchScreen = function (screen) {
            if (screen === 'start' && window.parent !== window) {
                window.parent.location.hash = '#/templates';
                return undefined;
            }
            return original(screen);
        };
    }

    // Миниатюра шаблона. Редактор писем v2 её при сохранении не делает (это делал его стартовый
    // экран, которого здесь нет), поэтому рисуем сами: письмо в скрытой рамке и снимок верха.
    const THUMB = { width: 300, height: 400, email: 600, capture: 800 };

    // Блоки передаются прямо генератору: холст конструктора не подменяется.
    const emailHtmlOf = (blocks) =>
        generateEmailHTML({ previewTheme: 'light', blocks: JSON.parse(JSON.stringify(blocks)) });

    async function makeThumbnail(blocks) {
        if (!blocks?.length || typeof html2canvas !== 'function' || typeof generateEmailHTML !== 'function') {
            return null;
        }
        const frame = document.createElement('iframe');
        frame.style.cssText = `position:fixed;left:-9999px;top:0;width:${THUMB.email}px;height:${THUMB.capture}px;border:0`;
        // Письмо рисуется без права выполнять скрипты: даже пропущенный очисткой код не сработает.
        frame.setAttribute('sandbox', 'allow-same-origin');
        try {
            const html = await emailHtmlOf(blocks);
            document.body.appendChild(frame);
            await new Promise((resolve) => {
                frame.onload = resolve;
                frame.contentDocument.open();
                frame.contentDocument.write(html);
                frame.contentDocument.close();
                setTimeout(resolve, 3000);
            });
            const shot = await html2canvas(frame.contentDocument.body, {
                backgroundColor: '#ffffff',
                scale: THUMB.width / THUMB.email,
                width: THUMB.email,
                height: THUMB.capture,
                windowWidth: THUMB.email,
                windowHeight: THUMB.capture,
                useCORS: true,
            });
            const canvas = document.createElement('canvas');
            canvas.width = THUMB.width;
            canvas.height = THUMB.height;
            canvas.getContext('2d').drawImage(shot, 0, 0);
            return canvas.toDataURL('image/png');
        } catch (error) {
            console.warn('[bridge] миниатюра не получилась', error);
            return null;
        } finally {
            frame.remove();
        }
    }

    // Панель согласования сохраняет правки вместе с новой миниатюрой.
    window.pochtelyeThumbnail = makeThumbnail;

    // editor/index.html?thumbnail=<id>: дорисовать миниатюру шаблону, у которого её нет
    // (страница «Шаблоны» открывает это в скрытой рамке).
    async function backfillThumbnail(id) {
        const path = `/api/templates/${encodeURIComponent(id)}`;
        const found = await v3(path);
        const preview = found.response.ok ? await makeThumbnail(found.body.data.blocks) : null;
        const version = found.response.ok ? found.body.data.updatedAt : undefined;
        const saved = preview
            ? await v3(path, jsonRequest('PATCH', { preview, expectedUpdatedAt: version }))
            : null;
        window.parent.postMessage(
            { type: 'pochtelye-thumbnail', id, saved: Boolean(saved?.response.ok) },
            window.location.origin,
        );
    }

    // «На согласование»: копия письма уходит редактору аудитории; окно запроса рисует приложение.
    // Кнопка есть, только если функция включена для группы (иначе сервер отвечает отказом).
    async function addApprovalButton() {
        const anchor = document.getElementById('btn-send-meeting');
        if (!anchor || window.parent === window) return;
        const { response } = await v3('/api/approvals/approvers');
        if (!response.ok) return;
        const button = document.createElement('button');
        button.type = 'button';
        button.id = 'btn-approval';
        button.className = 'btn-editor btn-meeting';
        button.textContent = 'На согласование';
        button.addEventListener('click', () => {
            if (!UserAppState.blocks.length) {
                Toast.warning('Письмо пустое: добавьте блоки или откройте шаблон');
                return;
            }
            const ref = UserAppState.currentTemplateRef;
            const blocks = UserAppState.blocks;
            makeThumbnail(blocks).then((preview) => window.parent.pochtelyeApproval?.({
                preview,
                templateId: ref && ref.type === 'personal' ? ref.id : null,
                name: document.getElementById('current-template-name')?.textContent.trim() || 'Новое письмо',
                category: UserAppState.currentTemplate?.category || '',
                blocks,
            }));
        });
        anchor.after(button);
    }

    // Этот обработчик добавлен раньше, чем в userApp.js, поэтому выполнится до запуска.
    document.addEventListener('DOMContentLoaded', openRequestedTemplate);
    // После загрузки: пока редактор запускается, он сам показывает стартовый экран.
    if (typeof window.addEventListener === 'function') {
        window.addEventListener('load', useTemplatesPage);
        window.addEventListener('load', () => addApprovalButton().catch((error) => console.error(error)));
    }

    window.fetch = async function (input, init) {
        const raw = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
        const url = new URL(raw, window.location.origin);
        const method = ((init && init.method) || (input instanceof Request ? input.method : 'GET')).toUpperCase();

        // Файлы данных редактора лежат рядом с ним, а не в корне сайта.
        if (url.pathname.startsWith('/data/')) {
            return nativeFetch(`/editor${url.pathname}${url.search}`, init);
        }

        const handler = handlers[`${method} ${url.pathname}`];
        if (handler) {
            try {
                return await handler(url, await readJsonBody(init));
            } catch (error) {
                console.error('[bridge]', method, url.pathname, error);
                return failure('Ошибка подключения к серверу', 502);
            }
        }

        if (UNAVAILABLE_PREFIXES.some((prefix) => url.pathname.startsWith(prefix))) {
            return failure(UNAVAILABLE, 501);
        }
        return nativeFetch(input, init);
    };
})();
