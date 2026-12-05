(() => {
  const root = document.querySelector('[data-checklist-dashboard]');
  if (!root) return;
  const setup = root.querySelector('[data-checklist-setup]');
  const status = root.querySelector('[data-checklist-status]');
  const preview = root.querySelector('[data-checklist-preview]');
  let serial = 0, controller, timer, page = 0, view = 'open', taskPage = 0;
  function notice(message, error = false) {
    status.textContent = message;
    status.setAttribute('role', error ? 'alert' : 'status');
  }
  function logs() {
    const toggle = setup.elements.log_enabled;
    const host = root.querySelector('[data-checklist-log-channel]');
    if (host && toggle) host.hidden = !toggle.checked;
  }
  async function refresh() {
    const request = ++serial;
    controller?.abort(); controller = new AbortController();
    const data = new FormData(setup);
    data.set('page', page); data.set('task_view', view);
    try {
      const response = await fetch(root.dataset.base + '/preview', {
        method: 'POST', body: data, signal: controller.signal,
      });
      const result = await response.json();
      if (request !== serial) return;
      if (!response.ok) throw new Error(result.error || 'Preview could not be updated.');
      preview.innerHTML = result.html;
      page = result.page;
      // Native controls are preview-only. Local paging and task-view controls stay interactive.
      for (const button of preview.querySelectorAll('button')) {
        const label = button.textContent.trim();
        if (['Previous', 'Next', 'Completed', 'Open tasks'].includes(label)) {
          button.dataset.checklistPreview = label;
          button.disabled = label === 'Previous' ? page === 0 :
            label === 'Next' ? page >= result.pages - 1 : false;
        }
      }
    } catch (error) {
      if (error.name !== 'AbortError') notice(error.message, true);
    }
  }
  function filters() {
    const state = root.querySelector('[name="task_filter"]')?.value || 'open';
    const category = root.querySelector('[name="category_filter"]')?.value ?? 'all';
    const matching = [...root.querySelectorAll('[data-task-done]')].filter(row =>
      row.dataset.taskDone === (state === 'completed' ? '1' : '0') &&
      (category === 'all' || row.dataset.taskCategory === category));
    const pages = Math.max(1, Math.ceil(matching.length / 20));
    taskPage = Math.min(taskPage, pages - 1);
    for (const row of root.querySelectorAll('[data-task-done]')) {
      const index = matching.indexOf(row);
      row.hidden = index < taskPage * 20 || index >= (taskPage + 1) * 20;
    }
    const empty = root.querySelector('[data-checklist-empty]');
    if (empty) empty.hidden = matching.length !== 0;
    const paging = root.querySelector('[data-checklist-task-page-status]');
    if (paging) {
      paging.textContent = `Page ${taskPage + 1} of ${pages}`;
      root.querySelector('[data-checklist-task-page="-1"]').disabled = taskPage === 0;
      root.querySelector('[data-checklist-task-page="1"]').disabled = taskPage >= pages - 1;
    }
  }
  root.addEventListener('change', event => {
    if (event.target.name === 'checklist_entry') {
      location.assign(root.dataset.base + '?channel=' + encodeURIComponent(event.target.value));
      return;
    }
    if (['task_filter', 'category_filter'].includes(event.target.name)) taskPage = 0;
    logs(); filters();
    if (event.target.closest('[data-checklist-setup]')) {
      clearTimeout(timer); timer = setTimeout(refresh, 250);
    }
  });
  setup.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(refresh, 400); });
  root.addEventListener('click', async event => {
    const button = event.target.closest('button'); if (!button) return;
    if (button.dataset.checklistTaskPage) {
      taskPage = Math.max(0, taskPage + Number(button.dataset.checklistTaskPage)); filters(); return;
    }
    if (button.hasAttribute('data-checklist-clear-due')) {
      button.closest('form').elements.due_at.value = ''; return;
    }
    if (button.dataset.checklistPreview) {
      const key = button.dataset.checklistPreview;
      if (key === 'Previous') page = Math.max(0, page - 1);
      else if (key === 'Next') page++;
      else { view = key === 'Completed' ? 'completed' : 'open'; page = 0; }
      await refresh(); return;
    }
    if (!button.hasAttribute('data-checklist-add-category')) return;
    const form = button.closest('form');
    const name = form.elements.inline_category_name.value.trim();
    if (!name) return notice('Enter a category name.', true);
    const data = new FormData();
    data.set('entry', root.dataset.channel); data.set('action', 'category-add');
    data.set('category_name', name); data.set('inline', '1');
    button.disabled = true;
    try {
      const response = await fetch(root.dataset.base, {method: 'POST', body: data,
        headers: {'X-Checklist-Request': 'json'}});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Category could not be created.');
      const picker = form.elements.category;
      let option = [...picker.options].find(option => option.value === String(result.id));
      if (!option) { option = new Option(result.name, result.id); picker.add(option); }
      picker.value = String(result.id); form.elements.inline_category_name.value = '';
      notice('Category selected. Choose a priority, then Save Task.');
    } catch (error) { notice(error.message, true); }
    finally { button.disabled = false; }
  });
  root.addEventListener('submit', async event => {
    const form = event.target, submitter = event.submitter;
    if (submitter?.value === 'discussion') return;
    event.preventDefault();
    const data = new FormData(form);
    if (submitter?.name) data.set(submitter.name, submitter.value);
    if (submitter) submitter.disabled = true;
    try {
      const response = await fetch(root.dataset.base, {method: 'POST', body: data,
        headers: {'X-Checklist-Request': 'json'}});
      if (response.redirected && response.ok) { location.assign(response.url); return; }
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Changes could not be saved.');
      notice('Changes saved.');
    } catch (error) { notice(error.message, true); }
    finally { if (submitter) submitter.disabled = false; }
  });
  logs(); filters(); refresh();
})();
