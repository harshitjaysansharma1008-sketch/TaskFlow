document.addEventListener('DOMContentLoaded', () => {
    const grid = document.getElementById('boards-grid');
    const emptyState = document.getElementById('empty-boards-state');
    const modal = document.getElementById('board-modal');
    const modalTitle = document.getElementById('board-modal-title');
    const form = document.getElementById('board-form');
    const idInput = document.getElementById('board-form-id');
    const nameInput = document.getElementById('board-name-input');
    const descInput = document.getElementById('board-desc-input');
    const cancelBtn = document.getElementById('board-modal-cancel');

    const openCreateModal = () => {
        idInput.value = '';
        nameInput.value = '';
        descInput.value = '';
        modalTitle.textContent = 'Create Board';
        modal.classList.remove('hidden');
        nameInput.focus();
    };

    const openEditModal = (id, name, desc) => {
        idInput.value = id;
        nameInput.value = name;
        descInput.value = desc || '';
        modalTitle.textContent = 'Edit Board';
        modal.classList.remove('hidden');
        nameInput.focus();
    };

    const closeModal = () => modal.classList.add('hidden');

    ['open-create-board-btn', 'open-create-board-btn-2', 'empty-create-board-btn'].forEach((btnId) => {
        const btn = document.getElementById(btnId);
        if (btn) btn.addEventListener('click', openCreateModal);
    });

    cancelBtn.addEventListener('click', closeModal);
    modal.addEventListener('click', (e) => {
        if (e.target === modal) closeModal();
    });

    const syncEmptyState = () => {
        const hasBoards = grid.querySelectorAll('.board-card').length > 0;
        grid.classList.toggle('hidden', !hasBoards);
        emptyState.classList.toggle('hidden', hasBoards);
    };

    const createBoardElement = (board) => {
        const article = document.createElement('article');
        article.className = 'board-card';
        article.dataset.boardId = board.id;

        const body = document.createElement('div');
        body.className = 'board-card-body';

        const link = document.createElement('a');
        link.href = `/boards/${board.id}`;
        link.className = 'board-card-title';
        link.textContent = board.name;

        const desc = document.createElement('p');
        desc.className = 'board-card-desc';
        desc.textContent = board.description || 'No description provided.';

        body.append(link, desc);

        const footer = document.createElement('div');
        footer.className = 'board-card-footer';

        const meta = document.createElement('span');
        meta.className = 'board-meta';
        meta.textContent = `${board.list_count ?? 0} lists · ${board.card_count ?? 0} cards`;

        const actions = document.createElement('div');
        actions.className = 'board-card-actions';

        const editBtn = document.createElement('button');
        editBtn.type = 'button';
        editBtn.className = 'btn-icon rename-board-btn';
        editBtn.textContent = 'Edit';
        editBtn.dataset.boardId = board.id;
        editBtn.dataset.boardName = board.name;
        editBtn.dataset.boardDesc = board.description || '';

        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 'btn-icon btn-icon-danger delete-board-btn';
        delBtn.textContent = 'Delete';
        delBtn.dataset.boardId = board.id;
        delBtn.dataset.boardName = board.name;

        actions.append(editBtn, delBtn);
        footer.append(meta, actions);
        article.append(body, footer);
        return article;
    };

    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const id = idInput.value.trim();
        const name = nameInput.value.trim();
        const description = descInput.value.trim();
        if (!name) return;

        try {
            if (id) {
                const res = await TaskFlow.apiFetch(`/api/boards/${id}`, {
                    method: 'PATCH',
                    body: JSON.stringify({ name, description })
                });
                const card = grid.querySelector(`.board-card[data-board-id="${id}"]`);
                if (card) {
                    card.querySelector('.board-card-title').textContent = res.board.name;
                    card.querySelector('.board-card-desc').textContent = res.board.description || 'No description provided.';
                    const editBtn = card.querySelector('.rename-board-btn');
                    editBtn.dataset.boardName = res.board.name;
                    editBtn.dataset.boardDesc = res.board.description || '';
                    card.querySelector('.delete-board-btn').dataset.boardName = res.board.name;
                }
                TaskFlow.toast('Board updated');
            } else {
                const res = await TaskFlow.apiFetch('/api/boards', {
                    method: 'POST',
                    body: JSON.stringify({ name, description })
                });
                grid.prepend(createBoardElement(res.board));
                syncEmptyState();
                TaskFlow.toast('Board created');
            }
            closeModal();
        } catch (err) {
            TaskFlow.toast(err.message, 'error');
        }
    });

    grid.addEventListener('click', async (e) => {
        const editBtn = e.target.closest('.rename-board-btn');
        if (editBtn) {
            openEditModal(
                editBtn.dataset.boardId,
                editBtn.dataset.boardName,
                editBtn.dataset.boardDesc
            );
            return;
        }

        const delBtn = e.target.closest('.delete-board-btn');
        if (delBtn) {
            const id = delBtn.dataset.boardId;
            const name = delBtn.dataset.boardName;
            const ok = await TaskFlow.confirm(
                'Delete Board',
                `Delete "${name}" and all its lists and cards? This cannot be undone.`
            );
            if (!ok) return;

            try {
                await TaskFlow.apiFetch(`/api/boards/${id}`, { method: 'DELETE' });
                const card = grid.querySelector(`.board-card[data-board-id="${id}"]`);
                if (card) card.remove();
                syncEmptyState();
                TaskFlow.toast('Board deleted');
            } catch (err) {
                TaskFlow.toast(err.message, 'error');
            }
        }
    });
});
