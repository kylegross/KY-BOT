"use strict";

(() => {
  const root = document.querySelector('[data-community-editor]');
  if (!root) return;
  const form = root.querySelector('form'), status = root.querySelector('[data-community-status]');
  const surface = root.querySelector('[data-community-surface]');
  const enabled = form.elements.namedItem('enabled');
  const publishLabel = () => { root.querySelector('[data-community-publish]').textContent = enabled.checked ? 'Publish panel' : 'Apply disabled settings'; };
  enabled.addEventListener('change', publishLabel); publishLabel();
  let timer, sequence = 0, controller, saving = false, dirty = false;
  const label = (text, input) => { const node = document.createElement('label'); node.append(text, input); return node; };
  const button = (text, callback) => {
    const node = document.createElement('button'); node.type = 'button'; node.className = 'button';
    node.textContent = text; node.addEventListener('click', callback); return node;
  };
  const input = (value, max, multiline = false) => {
    const node = document.createElement(multiline ? 'textarea' : 'input'); node.value = value || '';
    node.maxLength = max; return node;
  };
  const select = (choices, value) => {
    const node = document.createElement('select');
    for (const [key, text] of choices) node.add(new Option(text, key));
    node.value = value || choices[0][0]; return node;
  };
  const actions = (...buttons) => { const node = document.createElement('div'); node.className = 'setting-actions'; node.append(...buttons); return node; };
  function message(text, error = false) {
    status.textContent = text; status.setAttribute('role', error ? 'alert' : 'status');
  }
  function update() { dirty = true; clearTimeout(timer); timer = setTimeout(preview, 450); }
  function fields() { const data = new FormData(form); data.set('surface', surface.value); return data; }
  async function preview() {
    if (saving) return;
    const id = ++sequence; controller?.abort(); controller = new AbortController();
    try {
      const response = await fetch(location.pathname + '/preview', {method: 'POST', body: fields(), signal: controller.signal});
      const result = await response.json(); if (id !== sequence || saving) return;
      if (!response.ok) throw Error(result.error || 'The preview could not be updated.');
      const host = root.querySelector('[data-community-preview]'); host.innerHTML = result.html;
      host.querySelector('.role-message-preview')?.style.setProperty('border-left-color', result.color);
      message(dirty ? 'Unsaved changes · preview updated.' : 'Preview updated.');
    } catch (error) { if (id === sequence && error.name !== 'AbortError') message(error.message, true); }
  }
  // Use the shared compact multiple-choice presentation, preserving native form values.
  for (const native of form.querySelectorAll('select[multiple]')) {
    native.hidden = true;
    const picker = document.createElement('details'); picker.className = 'ticket-multi';
    const summary = document.createElement('summary'), choices = document.createElement('div');
    summary.dataset.standardHeading = 'true'; choices.className = 'ticket-multi-choices';
    picker.append(summary, choices); native.after(picker);
    const render = () => {
      summary.textContent = [...native.selectedOptions].map(option => option.text).join(', ') || 'Choose options…';
      choices.replaceChildren();
      for (const option of native.options) {
        if (option.hidden || option.disabled || option.parentElement.hidden || option.parentElement.disabled) continue;
        const check = document.createElement('input'); check.type = 'checkbox'; check.checked = option.selected;
        check.addEventListener('change', () => { option.selected = check.checked; native.dispatchEvent(new Event('change', {bubbles: true})); });
        const item = label(option.text, check); item.className = 'check'; choices.append(item);
      }
      if (!choices.children.length) choices.textContent = 'No available options in the selected categories.';
    };
    native.addEventListener('change', render); render();
  }
  function emojiControls(host) {
    for (const group of host.querySelectorAll('[data-ticket-emoji]')) {
      const picker = group.querySelector('select'), custom = group.querySelector('[data-custom-emoji]');
      const sync = () => { custom.hidden = picker.value !== 'custom'; };
      picker.addEventListener('change', sync); sync();
    }
  }
  emojiControls(form);
  const layouts = [ ['', 'Follow default'], ['trailing', 'Line to the right'], ['bracket', 'Lines above and below'], ['none', 'No lines'] ];
  function collection(name, hostSelector, addSelector, maximum, build, fresh) {
    const hidden = form.elements.namedItem(name), host = form.querySelector(hostSelector);
    if (!hidden || !host) return;
    let data = JSON.parse(hidden.value || '[]');
    const commit = () => { hidden.value = JSON.stringify(data); update(); };
    const render = () => {
      host.replaceChildren();
      data.forEach((item, index) => {
        const box = document.createElement('fieldset'), title = document.createElement('legend');
        title.textContent = `Section ${index + 1}`; box.append(title);
        const edit = (key, control) => { control.addEventListener('input', () => { item[key] = control.type === 'checkbox' ? control.checked : key === 'line_layout' ? control.value || null : control.value; commit(); }); return control; };
        build(box, item, edit, commit, render, data);
        const move = direction => { const to = index + direction; if (to < 0 || to >= data.length) return; [data[index], data[to]] = [data[to], data[index]]; commit(); render(); };
        const up = button('Move up', () => move(-1)), down = button('Move down', () => move(1));
        up.disabled = index === 0; down.disabled = index === data.length - 1;
        const remove = button('Remove section', () => { data.splice(index, 1); commit(); render(); });
        remove.disabled = name === 'advice_sections' && data.length === 1;
        box.append(actions(up, down, remove)); host.append(box);
      });
      form.querySelector(addSelector).disabled = data.length >= maximum;
    };
    form.querySelector(addSelector).addEventListener('click', () => {
      if (data.length >= maximum) return; data.push(fresh()); commit(); render();
    });
    render();
  }
  collection('sections', '[data-community-sections]', '[data-add-section]', 5,
    (box, item, edit) => {
      box.append(label('Heading', edit('heading', input(item.heading, 80))));
      box.append(label('Message', edit('body', input(item.body, 1500, true))));
      // Keep every supported native layout, rather than limiting the shared controls.
      const shared = JSON.parse(root.dataset.layouts || '[]');
      box.append(label('Heading layout', edit('line_layout', select(shared.length ? shared : layouts, item.line_layout || ''))));
    }, () => ({heading: 'New section', body: '', line_layout: null}));
  collection('advice_sections', '[data-advice-sections]', '[data-add-advice-section]', 4,
    (box, item, edit, commit, render, sections) => {
      box.append(label('Category heading', edit('heading', input(item.heading, 80))));
      const decorated = document.createElement('input'); decorated.type = 'checkbox'; decorated.checked = item.decorated;
      const decoratedLabel = label('Use KY BOT heading style', edit('decorated', decorated)); decoratedLabel.className = 'check'; box.append(decoratedLabel);
      item.rows.forEach((row, index) => {
        const group = document.createElement('fieldset'), legend = document.createElement('legend'); legend.textContent = `Choice ${index + 1}`; group.append(legend);
        const change = (key, control) => { control.addEventListener('input', () => { row[key] = control.value; commit(); }); return control; };
        group.append(label('Optional choice heading', change('heading', input(row.heading, 80))));
        group.append(label('Explanation', change('text', input(row.text, 1000, true))));
        group.append(label('Action', change('action', select([
          ['none', 'Explanation only'], ['join', 'Join · give View Advice'], ['leave', 'Leave · remove both advice roles'],
          ['give', 'Give Advice · give advice role'], ['ungive', 'Remove Advice Role'],
        ], row.action))));
        group.append(label('Button label', change('label', input(row.label, 80))));
        const emojiChoices = JSON.parse(root.dataset.emojis || '[]');
        if (row.emoji && !emojiChoices.some(([key]) => key === row.emoji)) emojiChoices.push([row.emoji, row.emoji + ' | selected emoji']);
        const emoji = select([['', 'No emoji'], ...emojiChoices, ['custom', 'Other emoji…']], row.emoji);
        const custom = input('', 100); const customLabel = label('Custom emoji', custom); customLabel.hidden = true;
        emoji.addEventListener('change', () => { customLabel.hidden = emoji.value !== 'custom'; row.emoji = emoji.value === 'custom' ? custom.value : emoji.value; commit(); });
        custom.addEventListener('input', () => { row.emoji = custom.value; commit(); });
        group.append(label('Button emoji', emoji), customLabel);
        const up = button('Move up', () => { [item.rows[index - 1], item.rows[index]] = [row, item.rows[index - 1]]; commit(); render(); });
        const down = button('Move down', () => { [item.rows[index + 1], item.rows[index]] = [row, item.rows[index + 1]]; commit(); render(); });
        up.disabled = index === 0; down.disabled = index === item.rows.length - 1;
        const remove = button('Remove choice', () => { item.rows.splice(index, 1); commit(); render(); }); remove.disabled = item.rows.length === 1;
        group.append(actions(up, down, remove)); box.append(group);
      });
      const add = button('Add choice', () => { item.rows.push({action: 'none', label: '', emoji: '', text: ''}); commit(); render(); });
      add.disabled = item.rows.length >= 4 || sections.reduce((count, section) => count + section.rows.length, 0) >= 6;
      box.append(actions(add));
    }, () => ({heading: '', decorated: true, rows: [{action: 'none', label: '', emoji: '', text: ''}]}));
  root.querySelector('[data-community-entry]')?.addEventListener('change', event => {
    if (dirty && !confirm('Leave this page and discard unsaved changes?')) return;
    dirty = false; location.search = new URLSearchParams({entry: event.target.value});
  });
  surface.addEventListener('change', preview);
  form.addEventListener('input', update); form.addEventListener('change', update);
  form.addEventListener('accent-preview', update);
  form.addEventListener('submit', async event => {
    event.preventDefault(); if (saving) return;
    clearTimeout(timer); ++sequence; controller?.abort(); saving = true;
    const data = fields(); data.set('action', event.submitter?.value || 'save');
    const buttons = [...form.querySelectorAll('button[type="submit"],button:not([type])')];
    buttons.forEach(node => node.disabled = true); message(data.get('action') === 'publish' ? enabled.checked ? 'Publishing panel…' : 'Applying disabled settings…' : 'Saving draft…');
    try {
      const response = await fetch(location.pathname, {method: 'POST', body: data, headers: {'Accept': 'application/json'}});
      if (response.redirected) { dirty = false; location.assign(response.url); return; }
      if (response.headers.get('Content-Type')?.includes('application/json')) {
        const result = await response.json();
        for (const name of ['entry', 'revision', 'draft_revision']) {
          if (result[name] != null) form.elements.namedItem(name).value = result[name];
        }
        throw Error(result.error || 'The settings could not be saved.');
      }
      const html = new DOMParser().parseFromString(await response.text(), 'text/html');
      throw Error(html.querySelector('[role="alert"],.settings-notice')?.textContent?.trim() || 'The settings could not be saved. Please try again.');
    } catch (error) { message(error.message, true); }
    finally { saving = false; buttons.forEach(node => node.disabled = false); }
  });
  window.addEventListener('beforeunload', event => { if (dirty) { event.preventDefault(); event.returnValue = ''; } });
  preview();
})();
