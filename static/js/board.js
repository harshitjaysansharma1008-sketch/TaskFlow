document.addEventListener('DOMContentLoaded', () => {
    const boardListsEl = document.getElementById('board-lists');
    const boardId = boardListsEl.dataset.boardId;

    // List Modal
    const listModal = document.getElementById('list-modal');
    const listModalTitle = document.getElementById('list-modal-title');
    const listForm = document.getElementById('list-form');
    const listIdInput = document.getElementById('list-form-id');
    const listTitleInput = document.getElementById('list-title-input');

    // Card Modal
    const cardModal = document.getElementById('card-modal');
    const cardModalTitle = document.getElementById('card-modal-title');
    const cardForm = document.getElementById('card-form');
    const cardIdInput = document.getElementById('card-form-id');
    const cardListIdInput = document.getElementById('card-form-list-id');
    const cardTitleInput = document.getElementById('card-title-input');
    const cardDescInput = document.getElementById('card-desc-input');
    const cardDeleteBtn = document.getElementById('card-delete-btn');

    // AI Modal
    const aiModal = document.getElementById('ai-modal');
    const aiLoading = document.getElementById('ai-loading');
    const aiResults = document.getElementById('ai-results');
    const aiSourceBadge = document.getElementById('ai-source-badge');

    const initCardSortable = (container) => {
        new Sortable(container, {
            group: 'kanban-cards',
            animation: 150,
            ghostClass: 'sortable-ghost',
            onEnd: async (evt) => {
                const cardEl = evt.item;
                const cardId = cardEl.dataset.cardId;
                const destListId = evt.to.dataset.listId;
                const newIndex = evt.newIndex;

                if (evt.from === evt.to && evt.oldIndex === evt.newIndex) return;

                try {
                    await TaskFlow.apiFetch(`/api/cards/${cardId}/move`, {
                        method: 'POST',
                        body: JSON.stringify({ dest_list_id: destListId, position: newIndex })
                    });
                } catch (err) {
                    // Revert DOM on failure
                    const refNode = evt.from.children[evt.oldIndex] || null;
                    evt.from.insertBefore(cardEl, refNode);
                    TaskFlow.toast(err.message || 'Failed to move card. Reverted.', 'error');
                }
            }
        });
    };

    document.querySelectorAll('.cards-container').forEach(initCardSortable);

    new Sortable(boardListsEl, {
        animation: 150,
        handle: '.list-header',
        draggable: '.kanban-list',
        ghostClass: 'sortable-ghost',
        onEnd: async (evt) => {
            if (evt.oldIndex === evt.newIndex) return;
            const listId = evt.item.dataset.listId;
            try {
                await TaskFlow.apiFetch(`/api/lists/${listId}/reorder`, {
                    method: 'POST',
                    body: JSON.stringify({ position: evt.newIndex })
                });
            } catch (err) {
                const refNode = boardListsEl.children[evt.oldIndex] || null;
                boardListsEl.insertBefore(evt.item, refNode);
                TaskFlow.toast(err.message || 'Failed to reorder list.', 'error');
            }
        }
    });

    // List Modal Actions
    const openListModal = (id = '', title = '') => {
        listIdInput.value = id;
        listTitleInput.value = title;
        listModalTitle.textContent = id ? 'Rename List' : 'Add List';
        listModal.classList.remove('hidden');
        listTitleInput.focus();
    };

    ['add-list-nav-btn', 'add-list-inline-btn'].forEach((id) => {
        const btn = document.getElementById(id);
        if (btn) btn.addEventListener('click', () => openListModal());
    });

    document.getElementById('list-modal-cancel').addEventListener('click', () => {
        listModal.classList.add('hidden');
    });

    const createListElement = (lst) => {
        const section = document.createElement('section');
        section.className = 'kanban-list';
        section.dataset.listId = lst.id;

        section.innerHTML = `
            <div class="list-header">
                <h2 class="list-title"></h2>
                <div class="list-actions">
                    <button type="button" class="btn-icon rename-list-btn" title="Rename list">Edit</button>
                    <button type="button" class="btn-icon btn-icon-danger delete-list-btn" title="Delete list">Del</button>
                </div>
            </div>
            <div class="cards-container" data-list-id="${lst.id}"></div>
            <button type="button" class="btn-add-card">+ Add a card</button>
        `;
        section.querySelector('.list-title').textContent = lst.title;
        initCardSortable(section.querySelector('.cards-container'));
        return section;
    };

    listForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const id = listIdInput.value.trim();
        const title = listTitleInput.value.trim();
        if (!title) return;

        try {
            if (id) {
                const res = await TaskFlow.apiFetch(`/api/lists/${id}`, {
                    method: 'PATCH',
                    body: JSON.stringify({ title })
                });
                const listEl = boardListsEl.querySelector(`.kanban-list[data-list-id="${id}"]`);
                if (listEl) listEl.querySelector('.list-title').textContent = res.list.title;
                TaskFlow.toast('List renamed');
            } else {
                const res = await TaskFlow.apiFetch(`/api/boards/${boardId}/lists`, {
                    method: 'POST',
                    body: JSON.stringify({ title })
                });
                const addCol = boardListsEl.querySelector('.add-list-column');
                boardListsEl.insertBefore(createListElement(res.list), addCol);
                TaskFlow.toast('List created');
            }
            listModal.classList.add('hidden');
        } catch (err) {
            TaskFlow.toast(err.message, 'error');
        }
    });

    // Card Modal Actions
    const openCardModal = (listId, card = null) => {
        cardListIdInput.value = listId;
        if (card) {
            cardIdInput.value = card.id;
            cardTitleInput.value = card.title;
            cardDescInput.value = card.description || '';
            cardModalTitle.textContent = 'Edit Card';
            cardDeleteBtn.classList.remove('hidden');
        } else {
            cardIdInput.value = '';
            cardTitleInput.value = '';
            cardDescInput.value = '';
            cardModalTitle.textContent = 'Add Card';
            cardDeleteBtn.classList.add('hidden');
        }
        cardModal.classList.remove('hidden');
        cardTitleInput.focus();
    };

    document.getElementById('card-modal-cancel').addEventListener('click', () => {
        cardModal.classList.add('hidden');
    });

    const renderCardContent = (cardEl, card) => {
        cardEl.dataset.title = card.title;
        cardEl.dataset.description = card.description || '';
        cardEl.innerHTML = '';
        const titleDiv = document.createElement('div');
        titleDiv.className = 'card-title';
        titleDiv.textContent = card.title;
        cardEl.appendChild(titleDiv);
        if (card.description) {
            const p = document.createElement('p');
            p.className = 'card-desc-preview';
            p.textContent = card.description;
            cardEl.appendChild(p);
        }
    };

    cardForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const cardId = cardIdInput.value.trim();
        const listId = cardListIdInput.value.trim();
        const title = cardTitleInput.value.trim();
        const description = cardDescInput.value.trim();
        if (!title) return;

        try {
            if (cardId) {
                const res = await TaskFlow.apiFetch(`/api/cards/${cardId}`, {
                    method: 'PATCH',
                    body: JSON.stringify({ title, description })
                });
                const cardEl = boardListsEl.querySelector(`.kanban-card[data-card-id="${cardId}"]`);
                if (cardEl) renderCardContent(cardEl, res.card);
                TaskFlow.toast('Card updated');
            } else {
                const res = await TaskFlow.apiFetch(`/api/lists/${listId}/cards`, {
                    method: 'POST',
                    body: JSON.stringify({ title, description })
                });
                const container = boardListsEl.querySelector(`.cards-container[data-list-id="${listId}"]`);
                if (container) {
                    const article = document.createElement('article');
                    article.className = 'kanban-card';
                    article.dataset.cardId = res.card.id;
                    renderCardContent(article, res.card);
                    container.appendChild(article);
                }
                TaskFlow.toast('Card added');
            }
            cardModal.classList.add('hidden');
        } catch (err) {
            TaskFlow.toast(err.message, 'error');
        }
    });

    cardDeleteBtn.addEventListener('click', async () => {
        const cardId = cardIdInput.value.trim();
        if (!cardId) return;
        const ok = await TaskFlow.confirm('Delete Card', 'Are you sure you want to delete this card?');
        if (!ok) return;

        try {
            await TaskFlow.apiFetch(`/api/cards/${cardId}`, { method: 'DELETE' });
            const cardEl = boardListsEl.querySelector(`.kanban-card[data-card-id="${cardId}"]`);
            if (cardEl) cardEl.remove();
            cardModal.classList.add('hidden');
            TaskFlow.toast('Card deleted');
        } catch (err) {
            TaskFlow.toast(err.message, 'error');
        }
    });

    // Delegated Board Clicks
    boardListsEl.addEventListener('click', async (e) => {
        const listEl = e.target.closest('.kanban-list');
        if (!listEl) return;
        const listId = listEl.dataset.listId;

        if (e.target.closest('.rename-list-btn')) {
            openListModal(listId, listEl.querySelector('.list-title').textContent);
            return;
        }

        if (e.target.closest('.delete-list-btn')) {
            const title = listEl.querySelector('.list-title').textContent;
            const ok = await TaskFlow.confirm('Delete List', `Delete "${title}" and all its cards?`);
            if (!ok) return;
            try {
                await TaskFlow.apiFetch(`/api/lists/${listId}`, { method: 'DELETE' });
                listEl.remove();
                TaskFlow.toast('List deleted');
            } catch (err) {
                TaskFlow.toast(err.message, 'error');
            }
            return;
        }

        if (e.target.closest('.btn-add-card')) {
            openCardModal(listId);
            return;
        }

        const cardEl = e.target.closest('.kanban-card');
        if (cardEl) {
            openCardModal(listId, {
                id: cardEl.dataset.cardId,
                title: cardEl.dataset.title,
                description: cardEl.dataset.description
            });
        }
    });

    // AI Summary
    const populateList = (elId, items) => {
        const ul = document.getElementById(elId);
        ul.innerHTML = '';
        if (!items || items.length === 0) {
            const li = document.createElement('li');
            li.textContent = 'None';
            ul.appendChild(li);
            return;
        }
        items.forEach((text) => {
            const li = document.createElement('li');
            li.textContent = text;
            ul.appendChild(li);
        });
    };

    document.getElementById('ai-summary-btn').addEventListener('click', async () => {
        aiModal.classList.remove('hidden');
        aiLoading.classList.remove('hidden');
        aiResults.classList.add('hidden');
        aiSourceBadge.textContent = 'Analyzing...';

        try {
            const res = await TaskFlow.apiFetch(`/api/boards/${boardId}/ai-summary`, {
                method: 'POST'
            });
            const s = res.summary;
            aiSourceBadge.textContent = s.source_label || s.source;
            const pct = Math.max(0, Math.min(100, Number(s.progress_percent) || 0));
            document.getElementById('ai-progress-pct').textContent = `${pct}%`;
            document.getElementById('ai-progress-fill').style.width = `${pct}%`;
            document.getElementById('ai-overall-text').textContent = s.overall_progress || '';

            populateList('ai-completed-list', s.completed_tasks);
            populateList('ai-inprogress-list', s.in_progress_tasks);
            populateList('ai-pending-list', s.pending_tasks);
            populateList('ai-bottlenecks-list', s.bottlenecks);
            populateList('ai-priorities-list', s.suggested_priorities);

            aiLoading.classList.add('hidden');
            aiResults.classList.remove('hidden');
        } catch (err) {
            aiModal.classList.add('hidden');
            TaskFlow.toast(err.message || 'Failed to generate AI summary.', 'error');
        }
    });

    document.getElementById('ai-modal-close').addEventListener('click', () => {
        aiModal.classList.add('hidden');
    });
});
