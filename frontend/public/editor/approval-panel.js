// approval-panel.js — панель согласования справа от письма.
// Согласующий щёлкает по блоку и пишет, что в нём поменять; правит письмо прямо на холсте,
// и правки сохраняются в шаблон пользователя. Просящий видит те же замечания по местам.
// Тексты людей вставляются только через textContent.

const ApprovalPanel = (() => {
    const BLOCK_NAMES = {
        banner: 'Баннер', text: 'Текст', heading: 'Заголовок', button: 'Кнопка', list: 'Список',
        important: 'Важно', divider: 'Разделитель', image: 'Картинка', spacer: 'Отступ',
        expert: 'Спикер', table: 'Таблица', canvas: 'Свободный блок',
    };
    const EXCERPT = 60;
    const OUTDATED = 'Шаблон уже изменили: откройте запрос заново';

    let state = null;

    function element(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function button(label, primary, onClick) {
        const node = element('button', `approval-btn${primary ? ' approval-btn--primary' : ''}`, label);
        node.type = 'button';
        node.addEventListener('click', onClick);
        return node;
    }

    const blockElement = (id) => document.querySelector(`#user-canvas [data-block-id="${Number(id)}"]`);

    /** «Текст: Мы стремимся сделать время…» — чтобы замечание было понятно и без щелчка. */
    function describe(node) {
        const row = node.querySelector('.editable-block--child') ? 'Колонки' : 'Блок';
        const type = BLOCK_NAMES[node.dataset.blockType] || row;
        const words = (node.innerText || '').replace(/\s+/g, ' ').trim();
        if (!words) return type;
        return `${type}: ${words.length > EXCERPT ? `${words.slice(0, EXCERPT)}…` : words}`;
    }

    function markNoted() {
        document.querySelectorAll('#user-canvas .approval-noted').forEach((n) => n.classList.remove('approval-noted'));
        state.notes.forEach((note) => note.blockId !== null && blockElement(note.blockId)?.classList.add('approval-noted'));
    }

    function focusBlock(id) {
        const node = id === null ? null : blockElement(id);
        if (!node) return;
        node.scrollIntoView({ behavior: 'smooth', block: 'center' });
        node.classList.add('approval-flash');
        setTimeout(() => node.classList.remove('approval-flash'), 1600);
    }

    function select(node) {
        document.querySelectorAll('#user-canvas .approval-selected').forEach((n) => n.classList.remove('approval-selected'));
        state.target = node ? { blockId: Number(node.dataset.blockId), block: describe(node) } : null;
        node?.classList.add('approval-selected');
        state.targetLabel.textContent = state.target ? state.target.block : 'К письму в целом. Щёлкните по блоку, чтобы выбрать место.';
    }

    function renderNotes() {
        const list = state.list;
        list.replaceChildren();
        if (!state.notes.length) list.append(element('p', 'approval-muted', 'Замечаний пока нет.'));
        state.notes.forEach((note, index) => {
            const item = element('div', 'approval-note');
            const place = element('button', 'approval-place', `${index + 1}. ${note.block || 'Письмо в целом'}`);
            place.type = 'button';
            place.addEventListener('click', () => focusBlock(note.blockId));
            item.append(place, element('div', 'approval-text', note.text));
            if (state.reviewer) {
                const remove = element('button', 'approval-remove', 'Удалить');
                remove.type = 'button';
                remove.addEventListener('click', () => saveNotes(state.notes.filter((_, i) => i !== index)));
                item.append(remove);
            }
            list.append(item);
        });
        markNoted();
    }

    async function request(method, path, body) {
        const response = await fetch(path, {
            method,
            headers: { 'Content-Type': 'application/json' },
            body: body === undefined ? undefined : JSON.stringify(body),
        });
        const payload = await response.json().catch(() => null);
        if (!response.ok) throw new Error(payload?.error?.message || 'Ошибка сервера');
        return payload.data;
    }

    async function guarded(action) {
        state.buttons.forEach((b) => { b.disabled = true; });
        try {
            await action();
            return true;
        } catch (error) {
            Toast.error(error.message);
            return false;
        } finally {
            state?.buttons.forEach((b) => { b.disabled = false; });
        }
    }

    const base = () => `/api/approvals/${encodeURIComponent(state.approval.id)}`;

    function saveNotes(notes) {
        return guarded(async () => {
            const saved = await request('PUT', `${base()}/notes`, { notes });
            state.notes = saved.notes;
            renderNotes();
        });
    }

    async function addNote() {
        const text = state.input.value.trim();
        if (!text) return;
        const place = state.target || { blockId: null, block: '' };
        // Не сохранилось: набранный текст остаётся в поле.
        if (await saveNotes([...state.notes, { ...place, text }])) state.input.value = '';
    }

    /**
     * Пишет в шаблон только настоящие правки и только поверх той версии, которую открывали:
     * иначе решение затёрло бы или одобрило то, что автор успел изменить.
     */
    async function saveLetter() {
        const path = `/api/templates/${encodeURIComponent(state.approval.templateId)}`;
        const changed = UserAppState.isDirty
            || JSON.stringify(UserAppState.blocks) !== JSON.stringify(UserAppState.originalBlocks);
        if (!changed) {
            const current = await request('GET', path);
            if (current.updatedAt !== state.version) throw new Error(OUTDATED);
            return;
        }
        const preview = await window.pochtelyeThumbnail?.(UserAppState.blocks);
        const saved = await request('PATCH', path, {
            blocks: UserAppState.blocks,
            expectedUpdatedAt: state.version,
            ...(preview ? { preview } : {}),
        });
        state.version = saved.updatedAt;
        UserAppState.isDirty = false;
        UserAppState.originalBlocks = JSON.parse(JSON.stringify(UserAppState.blocks));
    }

    function decide(status) {
        const comment = state.comment.value.trim();
        if (status !== 'approved' && !comment && !state.notes.length) {
            Toast.warning('Напишите, что поправить: замечание к блоку или общий комментарий');
            return;
        }
        guarded(async () => {
            await saveLetter();
            await request('POST', `${base()}/decide`, {
                status,
                comment,
                expectedUpdatedAt: state.version,
            });
            state.onDone();
        });
    }

    function reviewerControls(panel, footer) {
        state.targetLabel = element('div', 'approval-target');
        state.input = element('textarea', 'approval-input');
        state.input.rows = 3;
        state.input.maxLength = 1000;
        state.input.placeholder = 'Что поменять в этом месте';
        const add = button('Добавить замечание', false, addNote);
        // Форма замечания стоит над списком: щёлкнул по блоку — сразу пишешь, без прокрутки.
        const form = element('div', 'approval-form');
        form.append(element('h4', '', 'Новое замечание'), state.targetLabel, state.input, add);
        state.list.previousElementSibling.before(form);

        state.comment = element('textarea', 'approval-input');
        state.comment.rows = 1;
        state.comment.classList.add('approval-input--short');
        state.comment.maxLength = 2000;
        state.comment.placeholder = 'Общий комментарий (необязательно)';
        const save = button('Сохранить правки без решения', false, () => guarded(async () => {
            await saveLetter();
            Toast.success('Правки сохранены в шаблон пользователя');
        }));
        const approve = button('Согласовать', true, () => decide('approved'));
        const revision = button('На доработку', false, () => decide('revision'));
        const reject = button('Отклонить', false, () => decide('rejected'));
        const pair = element('div', 'approval-pair');
        pair.append(revision, reject);
        footer.append(state.comment, approve, pair, save);
        save.classList.add('approval-btn--quiet');
        state.buttons = [add, save, approve, revision, reject];

        document.getElementById('user-canvas').addEventListener('click', (event) => {
            const node = event.target.closest('[data-block-id]');
            if (!node) return;
            select(node);
            state.input.closest('.approval-form').scrollIntoView({ block: 'nearest' });
        }, true);
        select(null);
    }

    /** Доработанное уходит тому же согласующему тем же запросом. */
    function authorControls(footer) {
        const message = element('textarea', 'approval-input');
        message.rows = 2;
        message.maxLength = 2000;
        message.placeholder = 'Что доделали (необязательно)';
        const again = button('Отправить повторно', true, () => guarded(async () => {
            await saveLetter();
            await request('POST', `${base()}/resubmit`, { message: message.value.trim() });
            state.onDone();
        }));
        footer.append(message, again);
        state.buttons = [again];
    }

    /**
     * @param {object} approval - запрос из /api/approvals/{id}
     * @param {boolean} reviewer - согласующий и запрос ещё ждёт решения
     * @param {function} onDone - вернуться в раздел «Согласование»
     * @param {{author?: boolean, focus?: number|null}} [options] - открыл ли автор запроса и
     *   к какому блоку сразу перейти
     */
    function start(approval, reviewer, onDone, options = {}) {
        const panel = element('aside', 'approval-panel');
        // Версия шаблона, которую человек видит на холсте.
        const version = UserAppState.currentTemplate?.updated;
        state = { approval, reviewer, onDone, version, notes: approval.notes || [], buttons: [], target: null };
        const status = { pending: 'Ждёт решения', revision: 'На доработке', approved: 'Согласовано', rejected: 'Отклонено', withdrawn: 'Отозвано' }[approval.status];
        // Середина прокручивается, решения всегда на виду внизу.
        const body = element('div', 'approval-body');
        const footer = element('div', 'approval-footer');
        const back = element('button', 'approval-back', '← К разделу «Согласование»');
        back.type = 'button';
        back.addEventListener('click', onDone);
        body.append(back, element('h3', '', reviewer ? 'Проверка шаблона' : 'Согласование'));
        body.append(element('p', 'approval-muted', reviewer
            ? `От: ${approval.requesterName || '—'}. Правки письма сохраняются в шаблон пользователя.`
            : `Согласующий: ${approval.approverName || '—'}. ${status}.`));
        if (approval.message) body.append(element('p', 'approval-text', approval.message));
        if (approval.comment) body.append(element('p', 'approval-text', `Комментарий: ${approval.comment}`));
        state.list = element('div', 'approval-list');
        body.append(element('h4', '', 'Замечания'), state.list);
        panel.append(body);
        if (reviewer) reviewerControls(body, footer);
        if (options.author && approval.status === 'revision') authorControls(footer);
        if (footer.childElementCount) panel.append(footer);
        document.body.append(panel);
        document.body.classList.add('approval-open');
        if (reviewer) document.body.classList.add('approval-review');
        renderNotes();
        // Картинки письма дорисовываются не сразу: переходим к месту чуть позже.
        if (options.focus !== null && options.focus !== undefined) setTimeout(() => focusBlock(options.focus), 800);
        if (options.author && approval.status !== 'pending' && !approval.seen) {
            request('POST', `/api/approvals/seen?status=${approval.status}`).catch((error) => console.warn(error));
        }
        // Холст перерисовывается после каждой правки: пометки блоков ставим заново.
        new MutationObserver(() => markNoted()).observe(document.getElementById('user-canvas'), { childList: true });
    }

    return { start };
})();
window.ApprovalPanel = ApprovalPanel;
