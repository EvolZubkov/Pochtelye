// admin/scheduledBodyEditor.js — правка текста запланированного письма в
// конструкторе. Блоки письма временно занимают холст; прежнее содержимое
// холста возвращается после сохранения или отмены.

const ScheduledBodyEditor = (() => {
    const REVIEW_PREFIX = '[На согласование] ';

    /** Текущая правка или null. */
    let _session = null;

    const isActive = () => _session !== null;

    function _element(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    // Панель работает и в конструкторе (AppState), и в редакторе автора (UserAppState).
    const _isUser = () => typeof UserAppState !== 'undefined';

    function _snapshotCanvas() {
        if (_isUser()) {
            return {
                blocks: UserAppState.blocks,
                template: UserAppState.currentTemplate,
                templateRef: UserAppState.currentTemplateRef,
                original: UserAppState.originalBlocks,
                dirty: UserAppState.isDirty,
                screen: UserAppState.currentScreen,
                title: document.getElementById('current-template-name')?.textContent,
            };
        }
        return {
            blocks: AppState.blocks,
            blockIdCounter: AppState.blockIdCounter,
            template: TemplatesUI.currentTemplate,
            savedSnapshot: TemplatesUI.savedSnapshot,
            undoStack: AppState.undoStack,
            redoStack: AppState.redoStack,
        };
    }

    function _showUserCanvas(snapshot) {
        UserAppState.blocks = snapshot.blocks;
        UserAppState.currentTemplate = snapshot.template;
        UserAppState.currentTemplateRef = snapshot.templateRef;
        UserAppState.originalBlocks = snapshot.original;
        UserAppState.isDirty = snapshot.dirty;
        UserAppState.selectedBlockId = null;
        const title = document.getElementById('current-template-name');
        if (title && snapshot.title !== undefined) title.textContent = snapshot.title;
        switchScreen(snapshot.screen);
        updateUserEditorMeta();
        renderUserCanvas();
    }

    function _showCanvas(snapshot) {
        if (_isUser()) return _showUserCanvas(snapshot);
        const { blocks, blockIdCounter, template, savedSnapshot, undoStack, redoStack } = snapshot;
        // У письма и у прежнего холста своя история Ctrl+Z.
        AppState.undoStack = undoStack;
        AppState.redoStack = redoStack;
        AppState.blocks = blocks;
        AppState.blockIdCounter = blockIdCounter;
        AppState.selectedBlockId = null;
        TemplatesUI.currentTemplate = template;
        TemplatesUI.savedSnapshot = savedSnapshot;
        renderCanvas();
        renderSettings();
        if (typeof initializeBlockInteractions === 'function') initializeBlockInteractions();
        window.updateCanvasContext?.();
    }

    /** Холст письма: блоки, которыми его заменяет правка. */
    function _letterCanvas(blocks) {
        if (_isUser()) {
            return {
                blocks,
                template: null,
                templateRef: null,
                original: JSON.parse(JSON.stringify(blocks)),
                dirty: false,
                screen: 'editor',
                title: 'Правка запланированного письма',
            };
        }
        return {
            blocks,
            blockIdCounter: TemplatesUI.findMaxBlockId(blocks) + 1,
            template: null,
            savedSnapshot: null,
            undoStack: [],
            redoStack: [],
        };
    }

    function _buildBar(item, letter, title) {
        const bar = _element('div', 'sched-editbar');
        const sendAt = new Date(item.send_at).toLocaleString('ru-RU');
        const text = _element('div', 'sched-editbar-text');
        text.append(
            _element('strong', '', title || `Правка запланированного письма «${item.subject}»`),
            _element('span', '', `Уйдёт ${sendAt}. Правки этого письма, `
                + 'сделанные в Outlook, будут заменены.'),
        );

        const comment = _element('textarea', 'sched-input');
        comment.rows = 2;
        comment.value = letter.comment || '';
        comment.placeholder = 'Комментарий в начале письма';
        comment.style.display = letter.comment ? '' : 'none';

        const cancelButton = _element('button', 'sched-btn', 'Отмена');
        cancelButton.type = 'button';
        cancelButton.addEventListener('click', cancel);
        const saveButton = _element('button', 'sched-btn sched-btn--primary', 'Сохранить изменения');
        saveButton.type = 'button';
        saveButton.addEventListener('click', save);
        const actions = _element('div', 'sched-form-actions');
        actions.append(cancelButton, saveButton);

        bar.append(text, comment, actions);
        return { bar, comment, buttons: [cancelButton, saveButton] };
    }

    /**
     * @param {object} item - письмо из списка панели
     * @param {{blocks: object[], comment: string, review: boolean}} letter - локальная копия
     * @param {string} mailbox - ящик, в «Исходящих» которого лежит письмо
     * @param {object} [options]
     * @param {string} [options.title] - заголовок полосы
     * @param {string} [options.confirmText] - вопрос перед сохранением
     * @param {function(object)} [options.onBody] - получает готовый текст вместо
     *   отправки одного письма (правка всей рассылки)
     * @returns {boolean} открыта ли правка
     */
    function start(item, letter, mailbox, options = {}) {
        if (_session) {
            Toast.warning('Сначала сохраните или отмените текущую правку письма');
            return false;
        }
        const previous = _snapshotCanvas();
        const copy = JSON.parse(JSON.stringify(letter.blocks));
        // Миграция блоков «эксперт-лайт» есть только в конструкторе.
        const blocks = typeof migrateExpertLite === 'function' ? migrateExpertLite(copy) : copy;
        const view = _buildBar(item, letter, options.title);
        _session = { item, letter, mailbox, previous, options, ...view };
        _showCanvas(_letterCanvas(blocks));
        const canvas = document.getElementById(_isUser() ? 'user-canvas' : 'canvas');
        canvas.parentNode.insertBefore(view.bar, canvas);
        // Пока идёт правка, кнопки отправки скрыты: иначе уйдёт второе письмо.
        document.body.classList.add('sched-editing');
        return true;
    }

    function _finish() {
        const { bar, previous, options } = _session;
        _session = null;
        bar.remove();
        document.body.classList.remove('sched-editing');
        // Правка открыта «Моими отправками»: после неё редактор закрывается, холст не нужен.
        if (options.onDone) {
            options.onDone();
            return;
        }
        _showCanvas(previous);
    }

    function cancel() {
        if (!_session) return;
        if (!window.confirm('Выйти без сохранения? Письмо уйдёт в прежнем виде.')) return;
        _finish();
    }

    function _setBusy(busy) {
        const [cancelButton, saveButton] = _session.buttons;
        cancelButton.disabled = saveButton.disabled = busy;
        saveButton.textContent = busy ? 'Сохраняю…' : 'Сохранить изменения';
    }

    function _buildBody() {
        const { item, letter, comment } = _session;
        return ExchangeModals.buildScheduledBody({
            subject: item.subject.replace(REVIEW_PREFIX, ''),
            comment: comment.value,
            review: Boolean(letter.review),
            // рассылки уходят в светлой теме — как при первой отправке
            theme: letter.campaign_id ? 'light' : undefined,
        });
    }

    async function _post(body) {
        const { item, mailbox } = _session;
        const response = await fetch('/api/scheduled/body', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ...body, schedule_id: item.schedule_id, from_email: mailbox }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.success) {
            throw new Error(data.error || `Ошибка сервера (${response.status})`);
        }
    }

    async function save() {
        if (!_session) return;
        const current = _isUser() ? UserAppState.blocks : AppState.blocks;
        if (!current.length) {
            Toast.warning('Письмо пустое — добавьте блоки или нажмите «Отмена»');
            return;
        }
        const { options } = _session;
        const other = _isUser() ? UserAppState.currentTemplate : TemplatesUI.currentTemplate;
        if (other && !window.confirm(`Заменить текст письма шаблоном «${other.name}», `
            + 'который открыт на холсте?')) return;
        if (options.confirmText && !window.confirm(options.confirmText)) return;
        _setBusy(true);
        let body;
        try {
            body = await _buildBody();
            if (!options.onBody) await _post(body);
        } catch (error) {
            Toast.error(error.message);
            _setBusy(false);
            return;
        }
        _finish();
        if (options.onBody) {
            options.onBody(body);
        } else {
            Toast.success('Текст запланированного письма изменён');
        }
    }

    return { start, save, cancel, isActive };
})();
