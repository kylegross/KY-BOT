(() => {
  const root = document.querySelector('[data-automation-dashboard]');
  if (!root) return;
  const status = root.querySelector('[data-automation-status]');
  const form = root.querySelector('[data-automation-form]');
  const preview = root.querySelector('[data-automation-preview]');
  const notice = (message, error = false) => {
    status.textContent = message;
    status.setAttribute('role', error ? 'alert' : 'status');
  };
  const catalog = JSON.parse(root.dataset.channels);
  let serial = 0, controller, timer;
  async function refresh(scopeChanged = false) {
    clearTimeout(timer);
    if (!form || (!preview && form.dataset.automationView !== 'logs')) return;
    const request = ++serial;
    controller?.abort(); controller = new AbortController();
    const data = new FormData(form);
    data.set('scope_changed', scopeChanged ? '1' : '0');
    try {
      const response = await fetch(root.dataset.base + '/preview', {method: 'POST', body: data,
        signal: controller.signal});
      const result = await response.json();
      if (request !== serial) return;
      if (!response.ok) throw new Error(result.error || 'The preview could not be updated.');
      if (preview) preview.innerHTML = result.html;
      if (form.dataset.automationView === 'logs' && result.logs_source) {
        form.elements.source.value = result.logs_source;
        notice('Editing logging for the selected sources. Save logging applies these settings to all of them.');
      }
    } catch (error) { if (error.name !== 'AbortError') notice(error.message, true); }
  }
  const schedules = () => { clearTimeout(timer); timer = setTimeout(() => refresh(), 300); };
  function constraints() {
    if (!form) return;
    for (const group of ['threads', 'media']) {
      const area = form.querySelector(`[data-automation-specific="${group}"]`);
      if (area) area.hidden = form.elements[group].value !== 'specific';
    }
    const time = form.querySelector('[data-automation-custom-time]');
    if (time) time.hidden = form.elements.seconds.value !== 'custom';
    if (form.elements.media_only) {
      const media = form.elements.media_only.checked;
      if (media) form.elements.require_attachment.checked = true;
      // Keep the checked value successful in FormData while preventing a conflicting edit.
      form.elements.require_attachment.setAttribute('aria-disabled', String(media));
      for (const input of form.querySelectorAll('[name="content"]')) {
        input.disabled = media && !['image', 'video'].includes(input.value);
        if (input.disabled) input.checked = false;
      }
    }
  }
  for (const host of root.querySelectorAll('[data-automation-selected]')) {
    const scope = host.closest('form');
    const selected = [...host.querySelectorAll('[name="channels"]')].map(input => input.value);
    function render() {
      host.replaceChildren();
      if (!selected.length) {
        const empty = document.createElement('p'); empty.className = 'settings-help';
        empty.textContent = 'No channels selected.'; host.append(empty);
      }
      for (const id of selected) {
        const input = document.createElement('input'); input.type = 'hidden'; input.name = 'channels';
        input.value = id;
        const button = document.createElement('button'); button.type = 'button'; button.className = 'button';
        const label = catalog.find(channel => String(channel.id) === id)?.name || `Channel ${id}`;
        button.textContent = label + ' ×'; button.setAttribute('aria-label', 'Remove ' + label);
        button.addEventListener('click', () => {
          selected.splice(selected.indexOf(id), 1); render(); refresh(true);
        });
        host.append(input, button);
      }
    }
    scope.addEventListener('click', event => {
      const button = event.target.closest('button'); if (!button) return;
      if (button.hasAttribute('data-automation-add-channel')) {
        const id = scope.elements.channel_picker.value;
        if (!id) return notice('Choose a text channel first.', true);
        if (!selected.includes(id)) selected.push(id);
      } else if (button.hasAttribute('data-automation-add-category')) {
        const picker = scope.elements.channel_picker.closest('[data-channel-picker]');
        const category = picker.querySelector('[data-channel-categories]').value;
        if (category === '') return notice('Choose a channel category first.', true);
        for (const channel of catalog) if (String(channel.category) === category && !selected.includes(String(channel.id))) selected.push(String(channel.id));
      } else if (button.hasAttribute('data-automation-clear-channels')) selected.splice(0);
      else return;
      render(); refresh(true);
    });
    render();
  }
  root.addEventListener('change', event => { constraints(); if (event.target.closest('[data-automation-form]')) schedules(); });
  form?.addEventListener('input', schedules);
  root.addEventListener('click', event => {
    const button = event.target.closest('button'); if (!button) return;
    if (button.hasAttribute('data-automation-cancel-confirm')) root.querySelector('[data-automation-review]').replaceChildren();
    if (button.hasAttribute('data-automation-restore-starter')) {
      form.elements.starter_message.value = root.dataset.starter;
      schedules();
    }
    if (event.target.name === 'require_attachment' && form.elements.media_only.checked) {
      event.preventDefault(); form.elements.require_attachment.checked = true;
    }
  });
  root.addEventListener('submit', async event => {
    const target = event.target;
    if (target.method.toLowerCase() !== 'post') return;
    event.preventDefault();
    const button = event.submitter;
    const data = new FormData(target);
    if (button?.name) data.set(button.name, button.value);
    if (button) button.disabled = true;
    try {
      const response = await fetch(root.dataset.base, {method: 'POST', body: data,
        headers: {'X-Automation-Request': 'json'}});
      if (response.redirected && response.ok) { location.assign(response.url); return; }
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'The action could not be completed.');
      if (result.review_html) {
        const host = root.querySelector('[data-automation-review]'); host.innerHTML = result.review_html;
        host.scrollIntoView({block: 'start', behavior: 'smooth'});
      }
    } catch (error) { notice(error.message, true); }
    finally { if (button) button.disabled = false; }
  });
  constraints(); refresh();
})();
