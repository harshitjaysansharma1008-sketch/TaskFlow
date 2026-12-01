document.addEventListener('DOMContentLoaded', () => {
    const grid = document.getElementById('boards-grid');
    const emptyState = document.getElementById('empty-boards-state');
    const searchInput = document.getElementById('board-search-input');

    const modal = document.getElementById('board-modal');
    const modalTitle = document.getElementById('board-modal-title');
    const form = document.getElementById('board-form');
    const idInput = document.getElementById('board-form-id');
    const nameInput = document.getElementById('board-name-input');
    const descInput = document.getElementById('board-desc-input');
    const visSelect = document.getElementById('board-visibility-select');
    const colorInput = document.getElementById('board-color-input');
    const cancelBtn = document.getElementById('board-modal-cancel');

    const membersSection = document.getElementById('board-members-section');
    const addMemberForm = document.getElementById('add-member-form');
    const memberEmailInput = document.getElementById('member-email-input');
    const memberRoleSelect = document.getElementById('member-role-select');
    const membersList = document.getElementById('board-members-list');

    const openCreateModal = () => {
        if (!TaskFlow.isLoggedIn()) {
            TaskFlow.toast('Please log in or sign up to create a board.', 'error');
            TaskFlow.openAuthModal('login');
            return;
        }
        idInput.value = '';
        nameInput.value = '';
        descInput.value = '';
        visSelect.value = 'true';
        colorInput.value = '#4f46e5';
        modalTitle.textContent = 'Create Board';
        membersSection.classList.add('hidden');
        modal.classList.remove('hidden');
        nameInput.focus();
    };

    const loadMembers = async (boardId) => {
        membersList.innerHTML = '<li class="member-item">Loading...</li>';
        try {
            const res = await TaskFlow.apiFetch(`/api/boards/${boardId}/members`);
            membersList.innerHTML = '';
            if (!res.members.length) {
                membersList.innerHTML = '<li class="member-item">No members invited yet.</li>';
                return;
            }
            res.members.forEach((m) => {
                const li = document.createElement('li');
                li.className = 'member-item';
                li.innerHTML = `<span>${m.email} (${m.role})</span>`;
                const rmBtn = document.createElement('button');
                rmBtn.type = 'button';
                rmBtn.className = 'btn-icon btn-icon-danger';
                rmBtn.textContent = 'Remove';
                rmBtn.addEventListener('click', async () => {
                    try {
                        await TaskFlow.apiFetch(`/api/boards/${boardId}/members/${m.user_id}`, { method: 'DELETE' });
                        li.remove();
                        TaskFlow.toast('Member removed');
                    } catch (err) {
                        TaskFlow.toast(err.message, 'error');
                    }
                });
                li.appendChild(rmBtn);
                membersList.appendChild(li);
            });
        } catch (err) {
            membersList.innerHTML = `<li class="member-item">${err.message}</li>`;
        }
    };

    const openEditModal = (btn) => {
        const id = btn.dataset.boardId;
        idInput.value = id;
        nameInput.value = btn.dataset.boardName;
        descInput.value = btn.dataset.boardDesc || '';
        visSelect.value = btn.dataset.boardPublic === 'false' ? 'false' : 'true';
        colorInput.value = btn.dataset.boardColor || '#4f46e5';
        modalTitle.textContent = 'Board Settings';
        membersSection.classList.remove('hidden');
        modal.classList.remove('hidden');
        loadMembers(id);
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
        article.style.borderTop = `4px solid ${board.theme_color || '#4f46e5'}`;

        const body = document.createElement('div');
        body.className = 'board-card-body';

        const badges = document.createElement('div');
        badges.className = 'board-badges';
        badges.innerHTML = `<span class="badge ${board.is_public ? 'badge-public' : 'badge-private'}">${board.is_public ? 'Public' : 'Private'}</span>`;
        if (board.user_role === 'owner') {
            badges.innerHTML += '<span class="badge badge-owner">Owner</span>';
        } else if (board.user_role === 'member') {
            badges.innerHTML += '<span class="badge badge-member">Member</span>';
        }

        const link = document.createElement('a');
        link.href = `/boards/${board.id}`;
        link.className = 'board-card-title';
        link.textContent = board.name;

        const desc = document.createElement('p');
        desc.className = 'board-card-desc';
        desc.textContent = board.description || 'No description provided.';

        body.append(badges, link, desc);

        const footer = document.createElement('div');
        footer.className = 'board-card-footer';

        const meta = document.createElement('span');
        meta.className = 'board-meta';
        meta.textContent = `${board.list_count ?? 0} lists · ${board.card_count ?? 0} cards`;
        footer.appendChild(meta);

        if (board.user_role === 'owner') {
            const actions = document.createElement('div');
            actions.className = 'board-card-actions';

            const editBtn = document.createElement('button');
            editBtn.type = 'button';
            editBtn.className = 'btn-icon rename-board-btn';
            editBtn.textContent = 'Settings';
            editBtn.dataset.boardId = board.id;
            editBtn.dataset.boardName = board.name;
            editBtn.dataset.boardDesc = board.description || '';
            editBtn.dataset.boardPublic = board.is_public ? 'true' : 'false';
            editBtn.dataset.boardColor = board.theme_color || '#4f46e5';

            const delBtn = document.createElement('button');
            delBtn.type = 'button';
            delBtn.className = 'btn-icon btn-icon-danger delete-board-btn';
            delBtn.textContent = 'Delete';
            delBtn.dataset.boardId = board.id;
            delBtn.dataset.boardName = board.name;

            actions.append(editBtn, delBtn);
            footer.appendChild(actions);
        }

        article.append(body, footer);
        return article;
    };

    // Live Search
    let searchTimer = null;
    if (searchInput) {
        searchInput.addEventListener('input', () => {
            clearTimeout(searchTimer);
            searchTimer = setTimeout(async () => {
                const q = searchInput.value.trim();
                try {
                    const res = await TaskFlow.apiFetch(`/api/boards?q=${encodeURIComponent(q)}`);
                    grid.innerHTML = '';
                    res.boards.forEach((b) => grid.appendChild(createBoardElement(b)));
                    syncEmptyState();
                } catch (err) {
                    TaskFlow.toast(err.message, 'error');
                }
            }, 250);
        });
    }

    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const id = idInput.value.trim();
        const name = nameInput.value.trim();
        const description = descInput.value.trim();
        const is_public = visSelect.value === 'true';
        const theme_color = colorInput.value;
        if (!name) return;

        try {
            if (id) {
                await TaskFlow.apiFetch(`/api/boards/${id}`, {
                    method: 'PATCH',
                    body: JSON.stringify({ name, description, is_public, theme_color })
                });
                TaskFlow.toast('Board settings updated');
                window.location.reload();
            } else {
                const res = await TaskFlow.apiFetch('/api/boards', {
                    method: 'POST',
                    body: JSON.stringify({ name, description, is_public, theme_color })
                });
                grid.prepend(createBoardElement(res.board));
                syncEmptyState();
                TaskFlow.toast('Board created');
                closeModal();
            }
        } catch (err) {
            TaskFlow.toast(err.message, 'error');
        }
    });

    addMemberForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const boardId = idInput.value.trim();
        const email = memberEmailInput.value.trim();
        const role = memberRoleSelect.value;
        if (!boardId || !email) return;

        try {
            await TaskFlow.apiFetch(`/api/boards/${boardId}/members`, {
                method: 'POST',
                body: JSON.stringify({ email, role })
            });
            memberEmailInput.value = '';
            TaskFlow.toast('Member added');
            loadMembers(boardId);
        } catch (err) {
            TaskFlow.toast(err.message, 'error');
        }
    });

    grid.addEventListener('click', async (e) => {
        const editBtn = e.target.closest('.rename-board-btn');
        if (editBtn) {
            openEditModal(editBtn);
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
