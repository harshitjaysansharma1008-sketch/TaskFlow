document.addEventListener('DOMContentLoaded', () => {
    const boardListsEl = document.getElementById('board-lists');
    const boardId = boardListsEl.dataset.boardId;
    const canEdit = boardListsEl.dataset.canEdit === 'true';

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
    const cardSaveBtn = document.getElementById('card-save-btn');

    // Card Settings & Image
    const cardSettingsToggle = document.getElementById('card-settings-toggle');
    const cardSettingsPanel = document.getElementById('card-settings-panel');
    const cardColorInput = document.getElementById('card-color-input');
    const cardLabelInput = document.getElementById('card-label-input');
    const cardDueInput = document.getElementById('card-due-input');
    const cardImageFile = document.getElementById('card-image-file');
    const cardImageUploadBtn = document.getElementById('card-image-upload-btn');
    const cardImageRemoveBtn = document.getElementById('card-image-remove-btn');
    const cardImagePreviewWrap = document.getElementById('card-image-preview-wrap');
    const cardImagePreview = document.getElementById('card-image-preview');
    let currentImageData = '';

    // AI Modal
    const aiModal = document.getElementById('ai-modal');
    const aiLoading = document.getElementById('ai-loading');
    const aiResults = document.getElementById('ai-results');
    const aiSourceBadge = document.getElementById('ai-source-badge');

    const initCardSortable = (container) => {
        if (!canEdit) return;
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
                    const refNode = evt.from.children[evt.oldIndex] || null;
                    evt.from.insertBefore(cardEl, refNode);
                    TaskFlow.toast(err.message || 'Failed to move card. Reverted.', 'error');
                }
            }
        });
    };

    document.querySelectorAll('.cards-container').forEach(initCardSortable);

    if (canEdit) {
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
    }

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

    // Card Settings & Image Helpers
    const setCardColor = (color) => {
        cardColorInput.value = color || '#ffffff';
        document.querySelectorAll('#card-color-swatches .color-swatch').forEach((sw) => {
            sw.classList.toggle('active', sw.dataset.color === cardColorInput.value);
        });
    };

    const setCardImage = (dataUrl) => {
        currentImageData = dataUrl || '';
        if (currentImageData) {
            cardImagePreview.src = currentImageData;
            cardImagePreviewWrap.classList.remove('hidden');
            if (canEdit) cardImageRemoveBtn.classList.remove('hidden');
        } else {
            cardImagePreview.src = '';
            cardImagePreviewWrap.classList.add('hidden');
            cardImageRemoveBtn.classList.add('hidden');
        }
    };

    const readImageFile = (file) => {
        if (!file || !file.type.startsWith('image/')) return;
        if (file.size > 1_400_000) {
            TaskFlow.toast('Image is too large (max 1.4MB).', 'error');
            return;
        }
        const reader = new FileReader();
        reader.onload = () => setCardImage(reader.result);
        reader.readAsDataURL(file);
    };

    cardSettingsToggle.addEventListener('click', () => {
        cardSettingsPanel.classList.toggle('hidden');
    });

    document.querySelectorAll('#card-color-swatches .color-swatch').forEach((sw) => {
        sw.addEventListener('click', () => setCardColor(sw.dataset.color));
    });

    cardImageUploadBtn.addEventListener('click', () => cardImageFile.click());
    cardImageFile.addEventListener('change', (e) => {
        if (e.target.files[0]) readImageFile(e.target.files[0]);
    });
    cardImageRemoveBtn.addEventListener('click', () => setCardImage(''));

    // Clipboard paste inside Card Modal
    cardModal.addEventListener('paste', (e) => {
        if (!canEdit) return;
        const items = e.clipboardData?.items || [];
        for (const item of items) {
            if (item.type.startsWith('image/')) {
                e.preventDefault();
                readImageFile(item.getAsFile());
                TaskFlow.toast('Image pasted from clipboard');
                break;
            }
        }
    });

    // Card Modal Actions
    const openCardModal = (listId, card = null) => {
        cardListIdInput.value = listId;
        cardSettingsPanel.classList.add('hidden');
        if (card) {
            cardIdInput.value = card.id;
            cardTitleInput.value = card.title;
            cardDescInput.value = card.description || '';
            cardLabelInput.value = card.label || '';
            cardDueInput.value = card.dueDate || '';
            setCardColor(card.color || '#ffffff');
            setCardImage(card.image || '');
            cardModalTitle.textContent = canEdit ? 'Edit Card' : 'Card Details';
            cardDeleteBtn.classList.toggle('hidden', !canEdit);
        } else {
            cardIdInput.value = '';
            cardTitleInput.value = '';
            cardDescInput.value = '';
            cardLabelInput.value = '';
            cardDueInput.value = '';
            setCardColor('#ffffff');
            setCardImage('');
            cardModalTitle.textContent = 'Add Card';
            cardDeleteBtn.classList.add('hidden');
        }

        cardTitleInput.readOnly = !canEdit;
        cardDescInput.readOnly = !canEdit;
        cardSaveBtn.classList.toggle('hidden', !canEdit);
        cardSettingsToggle.classList.toggle('hidden', !canEdit);
        cardImageUploadBtn.classList.toggle('hidden', !canEdit);

        cardModal.classList.remove('hidden');
        cardTitleInput.focus();
    };

    document.getElementById('card-modal-cancel').addEventListener('click', () => {
        cardModal.classList.add('hidden');
    });

    const renderCardContent = (cardEl, card) => {
        cardEl.dataset.title = card.title;
        cardEl.dataset.description = card.description || '';
        cardEl.dataset.color = card.color || '#ffffff';
        cardEl.dataset.label = card.label || '';
        cardEl.dataset.dueDate = card.due_date || '';
        cardEl.dataset.image = card.image_data || '';
        cardEl.style.backgroundColor = card.color || '#ffffff';
        cardEl.innerHTML = '';

        if (card.image_data) {
            const img = document.createElement('img');
            img.src = card.image_data;
            img.alt = 'Card attachment';
            img.className = 'card-thumb';
            cardEl.appendChild(img);
        }

        if (card.label || card.due_date) {
            const badges = document.createElement('div');
            badges.className = 'card-badges';
            if (card.label) {
                const span = document.createElement('span');
                span.className = 'card-label-badge';
                span.textContent = card.label;
                badges.appendChild(span);
            }
            if (card.due_date) {
                const span = document.createElement('span');
                span.className = 'card-due-badge';
                span.textContent = card.due_date;
                badges.appendChild(span);
            }
            cardEl.appendChild(badges);
        }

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
        if (!canEdit) return;
        const cardId = cardIdInput.value.trim();
        const listId = cardListIdInput.value.trim();
        const title = cardTitleInput.value.trim();
        const description = cardDescInput.value.trim();
        const color = cardColorInput.value;
        const label = cardLabelInput.value.trim();
        const due_date = cardDueInput.value;
        if (!title) return;

        const payload = { title, description, color, label, due_date, image_data: currentImageData };

        try {
            if (cardId) {
                const res = await TaskFlow.apiFetch(`/api/cards/${cardId}`, {
                    method: 'PATCH',
                    body: JSON.stringify(payload)
                });
                const cardEl = boardListsEl.querySelector(`.kanban-card[data-card-id="${cardId}"]`);
                if (cardEl) renderCardContent(cardEl, res.card);
                TaskFlow.toast('Card updated');
            } else {
                const res = await TaskFlow.apiFetch(`/api/lists/${listId}/cards`, {
                    method: 'POST',
                    body: JSON.stringify(payload)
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
        if (!cardId || !canEdit) return;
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

        if (e.target.closest('.list-ai-btn')) {
            openSummaryModal(`/api/lists/${listId}/ai-summary`, 'List AI Summary');
            return;
        }

        if (canEdit && e.target.closest('.rename-list-btn')) {
            openListModal(listId, listEl.querySelector('.list-title').textContent);
            return;
        }

        if (canEdit && e.target.closest('.delete-list-btn')) {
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

        if (canEdit && e.target.closest('.btn-add-card')) {
            openCardModal(listId);
            return;
        }

        const cardEl = e.target.closest('.kanban-card');
        if (cardEl) {
            openCardModal(listId, {
                id: cardEl.dataset.cardId,
                title: cardEl.dataset.title,
                description: cardEl.dataset.description,
                color: cardEl.dataset.color,
                label: cardEl.dataset.label,
                dueDate: cardEl.dataset.dueDate,
                image: cardEl.dataset.image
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

    const openSummaryModal = async (endpoint, modalHeading) => {
        document.getElementById('ai-modal-title').textContent = modalHeading;
        aiModal.classList.remove('hidden');
        aiLoading.classList.remove('hidden');
        aiResults.classList.add('hidden');
        aiSourceBadge.textContent = 'Analyzing...';

        const extraMeta = document.getElementById('metadata-extra-sections');

        try {
            const res = await TaskFlow.apiFetch(endpoint, { method: 'POST' });
            const s = res.summary;
            aiSourceBadge.textContent = s.source_label || s.source || 'Summary';

            if (s.source === 'rule-based') {
                // Meta Data view
                document.getElementById('ai-overall-text').textContent = s.overall_summary || '';
                document.getElementById('ai-sec1-title').textContent = 'Lists Overview';
                document.getElementById('ai-sec2-title').textContent = 'Labeled Cards';
                populateList('ai-sec1-list', s.lists_overview);
                populateList('ai-sec2-list', s.labeled_cards);
                populateList('meta-due-list', s.due_dates);
                populateList('meta-insights-list', s.insights);
                extraMeta.classList.remove('hidden');
            } else if (s.key_items !== undefined) {
                // List-level AI summary
                document.getElementById('ai-overall-text').textContent = s.overview || '';
                document.getElementById('ai-sec1-title').textContent = 'Key Items';
                document.getElementById('ai-sec2-title').textContent = 'Suggested Next Step';
                populateList('ai-sec1-list', s.key_items);
                populateList('ai-sec2-list', s.suggested_next_step ? [s.suggested_next_step] : []);
                extraMeta.classList.add('hidden');
            } else {
                // Clean Board AI Summary
                document.getElementById('ai-overall-text').textContent = s.overview || '';
                document.getElementById('ai-sec1-title').textContent = 'Key Highlights';
                document.getElementById('ai-sec2-title').textContent = 'Suggestions';
                populateList('ai-sec1-list', s.highlights);
                populateList('ai-sec2-list', s.suggestions);
                extraMeta.classList.add('hidden');
            }

            aiLoading.classList.add('hidden');
            aiResults.classList.remove('hidden');
        } catch (err) {
            aiModal.classList.add('hidden');
            TaskFlow.toast(err.message || 'Failed to generate summary.', 'error');
        }
    };

    document.getElementById('metadata-btn').addEventListener('click', () => {
        openSummaryModal(`/api/boards/${boardId}/metadata`, 'Board Meta Data');
    });

    document.getElementById('ai-summary-btn').addEventListener('click', () => {
        openSummaryModal(`/api/boards/${boardId}/ai-summary`, 'AI Board Summary');
    });

    document.getElementById('ai-modal-close').addEventListener('click', () => {
        aiModal.classList.add('hidden');
    });

    // Floating Board Chatbot (session-only)
    const chatPanel = document.getElementById('chatbot-panel');
    const chatToggle = document.getElementById('chatbot-toggle');
    const chatClose = document.getElementById('chatbot-close');
    const chatForm = document.getElementById('chatbot-form');
    const chatInput = document.getElementById('chatbot-input');
    const chatMessages = document.getElementById('chatbot-messages');

    const appendChatMsg = (text, sender) => {
        const div = document.createElement('div');
        div.className = `chat-msg chat-msg-${sender}`;
        div.textContent = text;
        chatMessages.appendChild(div);
        chatMessages.scrollTop = chatMessages.scrollHeight;
        return div;
    };

    chatToggle.addEventListener('click', () => {
        chatPanel.classList.toggle('hidden');
        if (!chatPanel.classList.contains('hidden')) chatInput.focus();
    });
    chatClose.addEventListener('click', () => chatPanel.classList.add('hidden'));

    chatForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const q = chatInput.value.trim();
        if (!q) return;
        chatInput.value = '';
        appendChatMsg(q, 'user');
        const thinkingEl = appendChatMsg('Thinking...', 'bot');

        try {
            const res = await TaskFlow.apiFetch(`/api/boards/${boardId}/chat`, {
                method: 'POST',
                body: JSON.stringify({ question: q })
            });
            thinkingEl.textContent = res.answer;
        } catch (err) {
            thinkingEl.textContent = err.message || 'Could not get a response.';
        }
        chatMessages.scrollTop = chatMessages.scrollHeight;
    });
});
