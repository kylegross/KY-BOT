(() => {
  const root = document.querySelector('[data-welcome-editor]');
  if (!root) return;
  let config = JSON.parse(root.dataset.config), step = 0, selectedPanel = 'journey';
  let dirty = false, timer, serial = 0, previewController;
  const form = root.querySelector('[data-welcome-form]');
  const status = root.querySelector('[data-welcome-status]');
  const optionHomes = ['onboarding_enabled', 'config.require_staff', 'config.require_rules', 'config.public_rules'].map(key => {
    const node = form.querySelector(`[name="${key}"]`).closest('label');
    const anchor = document.createComment(key); node.before(anchor); return {node, anchor};
  });
  const steps = [
    ['Channels', 'Entry options & channels', 'Choose the entry checks and member destinations.'],
    ['Roles & Rules', 'Roles, rules & access', 'Choose roles, entry checks, and optional server rules.'],
    ['Questions & Tickets', 'Questions & ticket behavior', 'Add up to five questions and configure reminders.'],
    ['Panel Design', 'Customize your panels', 'Choose a panel and edit it below its live preview.'],
    ['Options & Publish', 'On/off controls & publishing', 'Change the options, choose private logging, and publish.'],
  ];
  function syncMode() {
    const staff = form.querySelector('[name="config.require_staff"]').checked;
    const agreement = form.querySelector('[name="config.require_rules"]');
    root.querySelector('[data-staff-ticket-settings]').hidden = !staff;
    root.querySelector('[data-rules-only-note]').hidden = staff;
    root.querySelector('[data-rules-only-note]').textContent = agreement.checked
      ? 'Members read and accept the rules, then receive the member role. No staff ticket or intake questions are needed.'
      : 'Members receive the member role when they select Enter the server. No rules check, staff ticket, or intake questions are needed.';
    steps[2] = staff
      ? ['Questions & Tickets', 'Questions & ticket behavior', 'Add up to five questions and configure reminders.']
      : ['Entry Flow', 'Member entry', agreement.checked ? 'Members accept the rules and receive access directly.' : 'Members enter without a rules check or staff review.'];
    root.querySelector('[data-step="2"] span').textContent = steps[2][0];
    const picker = root.querySelector('[name="panel_key"]');
    const ticketPanels = ['onboarding', 'ticket', 'reminder', 'denied', 'expired'];
    for (const option of picker.options) {
      option.hidden = option.disabled = !staff && ticketPanels.includes(option.value);
    }
    if (!staff && ticketPanels.includes(selectedPanel)) {
      picker.value = 'welcome'; loadPanel('welcome');
    }
    return staff;
  }
  const get = (obj, path) => path.split('.').reduce((value, part) => value?.[part], obj);
  function set(obj, path, value) {
    const parts = path.split('.'); let cursor = obj;
    for (const part of parts.slice(0, -1)) cursor = cursor[part] ??= {};
    cursor[parts.at(-1)] = value;
  }
  function message(text, error = false) {
    status.textContent = text; status.setAttribute('role', error ? 'alert' : 'status');
    root.querySelector('[data-reset-draft]').hidden = !error;
  }
  function flush() {
    for (const input of form.querySelectorAll('[name^="config."], [name^="panel."]')) {
      const panel = input.name.startsWith('panel.'), path = input.name.slice(panel ? 6 : 7);
      if (panel && !input.closest('[data-panel-editor]')) continue;
      let value = input.type === 'checkbox' ? input.checked : input.multiple
        ? [...input.selectedOptions].map(option => option.value) : input.value;
      if (input.type === 'hidden' && ['true', 'false'].includes(value)) value = value === 'true';
      if (path.endsWith('line_layout') || path.endsWith('line_finish') || path.endsWith('_color')) value ||= null;
      if (path === 'button_emoji') value ||= null;
      // Keep Discord IDs as strings. Converting them to Number loses precision.
      set(panel ? config.panels[selectedPanel] : config, path, value);
    }
    config.rules_list = form.querySelector('[name="rules_text"]').value.split('\n').map(rule => rule.trim()).filter(Boolean);
    config.questions = [...root.querySelectorAll('[data-question]')].map(input => input.value.trim()).filter(Boolean);
    config.saved_replies = {};
    const replyLines = form.querySelector('[name="saved_replies"]').value.split('\n');
    for (const line of replyLines.filter(line => line.trim())) {
      const split = line.indexOf(' | ');
      if (split < 1) throw new Error('Use name | message for each saved reply.');
      config.saved_replies[line.slice(0, split).trim()] = line.slice(split + 3).trim();
    }
    config.panels[selectedPanel].roles_button_emoji = null;
    return config;
  }
  function questions(values = config.questions) {
    const list = root.querySelector('[data-questions]'); list.replaceChildren();
    for (const [index, value] of (values.length ? values : ['']).entries()) {
      const li = document.createElement('li'), image = document.createElement('img');
      image.src = `/dashboard/art/welcome-number-${index + 1}.png`; image.alt = String(index + 1);
      const label = document.createElement('label'); label.append('Question');
      const input = document.createElement('input'); input.dataset.question = ''; input.value = value;
      input.maxLength = 45; input.setAttribute('aria-label', `Question ${index + 1}`); label.append(input);
      const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'button';
      remove.textContent = 'Remove'; remove.dataset.removeQuestion = index;
      li.append(image, label, remove); list.append(li);
    }
    root.querySelector('[data-add-question]').disabled = list.children.length >= 5;
  }
  function customSections() {
    const host = root.querySelector('[data-panel-editor] [data-welcome-sections]'); host.replaceChildren();
    config.panels[selectedPanel].appearance.sections.forEach((section, index) => {
      const fieldset = document.createElement('fieldset'), legend = document.createElement('legend');
      legend.textContent = `Section ${index + 1}`; fieldset.append(legend);
      for (const [key, label] of [['heading', 'Heading'], ['body', 'Message']]) {
        const wrapper = document.createElement('label'); wrapper.append(label);
        const input = document.createElement(key === 'body' ? 'textarea' : 'input');
        input.name = `panel.appearance.sections.${index}.${key}`; input.value = section[key] || '';
        input.maxLength = key === 'body' ? 1500 : 200; wrapper.append(input); fieldset.append(wrapper);
      }
      const remove = document.createElement('button'); remove.className = 'button'; remove.type = 'button';
      remove.dataset.removeSection = index; remove.textContent = 'Remove section'; fieldset.append(remove);
      host.append(fieldset);
    });
  }
  function loadPanel(key) {
    const rulesControls = root.querySelector('[data-rules-list-controls]');
    root.querySelector('[data-rules-list-home]').prepend(rulesControls);
    selectedPanel = key;
    const template = root.querySelector(`[data-panel-template="${key}"]`);
    root.querySelector('[data-panel-editor]').replaceChildren(template.content.cloneNode(true));
    for (const input of root.querySelectorAll('[data-panel-editor] [name^="panel."]')) {
      let value = get(config.panels[key], input.name.slice(6));
      if (input.name.endsWith('.styling') && value) {
        input.value = typeof value === 'string' ? value : JSON.stringify(value);
      }
      if (input.type === 'checkbox') input.checked = Boolean(value);
      else if (input.type !== 'file' && input.type !== 'hidden') input.value = value ?? '';
    }
    positionRules();
    const saved = root.querySelector('[data-saved-colors]');
    for (const [name, color] of Object.entries(config.panels[key].appearance.saved_colors)) {
      saved?.add(new Option(name, color));
    }
    customSections();
    // Let the shared dashboard color controls initialize newly inserted fields.
    root.dispatchEvent(new CustomEvent('welcome:panel-loaded', {bubbles: true}));
  }
  function positionRules() {
    const inPanel = step === 3 && ['rules', 'entry_rules'].includes(selectedPanel);
    const host = root.querySelector(inPanel ? '[data-panel-rules-host]' : '[data-rules-list-home]');
    host.prepend(root.querySelector('[data-rules-list-controls]'));
    root.querySelector('[data-rules-list-moved]').hidden = !inPanel;
  }
  function body(action) {
    const data = new FormData(); data.set('welcome_config', JSON.stringify(flush()));
    data.set('revision', root.dataset.revision); data.set('source_revision', root.dataset.sourceRevision);
    data.set('onboarding_enabled', form.querySelector('[name="onboarding_enabled"]').checked ? 'on' : 'off');
    data.set('action', action); return data;
  }
  async function preview() {
    if (step === 4) return;
    const request = ++serial; previewController?.abort(); previewController = new AbortController();
    try {
      const staff = syncMode();
      const panel = ['journey', 'rules', staff ? 'onboarding' : 'welcome', selectedPanel][step];
      const data = body('preview'); data.set('panel', panel);
      const response = await fetch(root.dataset.base + '/preview', {method: 'POST', body: data, signal: previewController.signal});
      const result = await response.json();
      if (request !== serial || step === 4) return;
      if (!response.ok) throw new Error(result.error || 'The preview could not be updated.');
      const host = root.querySelector('[data-welcome-preview]'); host.innerHTML = result.html;
      host.style.setProperty('--accent', result.color);
      message(dirty ? 'Unsaved changes · preview updated.' : 'Preview updated.');
    } catch (error) { if (error.name !== 'AbortError') message(error.message, true); }
  }
  function update() { dirty = true; clearTimeout(timer); timer = setTimeout(preview, 400); }
  function go(index) {
    try { flush(); } catch (error) { message(error.message, true); return; }
    step = index;
    for (const {node, anchor} of optionHomes) {
      if (step === 4) root.querySelector('[data-final-entry-options]').append(node);
      else if (step === 0) root.querySelector('[data-initial-entry-options]').append(node);
      else anchor.after(node);
    }
    syncMode();
    positionRules();
    root.querySelectorAll('[data-step]').forEach(button => {
      if (Number(button.dataset.step) === step) button.setAttribute('aria-current', 'step');
      else button.removeAttribute('aria-current');
    });
    root.querySelectorAll('[data-step-settings]').forEach(section => section.hidden = Number(section.dataset.stepSettings) !== step);
    root.querySelector('[data-step-count]').textContent = `STEP ${step + 1} OF 5`;
    root.querySelector('[data-step-title]').textContent = steps[step][1];
    root.querySelector('[data-step-hint]').textContent = steps[step][2];
    root.querySelector('[data-previous]').hidden = step === 0;
    root.querySelector('[data-continue]').hidden = step === 4;
    root.querySelector('[data-publish]').hidden = step !== 4;
    root.querySelector('[data-preview-container]').hidden = step === 4;
    if (step < 4) root.querySelector('[data-continue]').textContent = `Continue to ${steps[step + 1][0]} →`;
    preview();
  }
  async function save(action) {
    clearTimeout(timer); ++serial; previewController?.abort();
    let data;
    try { data = body(action); } catch (error) { message(error.message, true); return; }
    const controls = [...root.querySelectorAll('button')]; controls.forEach(button => button.disabled = true);
    message(action === 'publish' ? 'Publishing welcome setup…' : 'Saving…');
    try {
      const response = await fetch(root.dataset.base, {method: 'POST', body: data});
      const result = await response.json();
      if ('revision' in result) root.dataset.revision = result.revision || '';
      if ('source_revision' in result) root.dataset.sourceRevision = result.source_revision || '';
      if (result.reload) { dirty = false; location.reload(); return; }
      if (!response.ok) throw new Error(result.error || 'The changes could not be saved.');
      if (action === 'disable') {
        root.querySelector('[data-welcome-action="disable"]').hidden = true;
        form.querySelector('[name="onboarding_enabled"]').checked = false;
      }
      if (action === 'publish') root.querySelector('[data-welcome-action="disable"]').hidden = !form.querySelector('[name="onboarding_enabled"]').checked;
      dirty = false; message(result.message);
    } catch (error) { message(error.message, true); }
    finally { controls.forEach(button => button.disabled = false); root.querySelector('[data-add-question]').disabled = root.querySelector('[data-questions]').children.length >= 5; }
  }
  root.addEventListener('input', event => {
    if (event.target.matches('input,textarea,select')) update();
  });
  root.addEventListener('accent-preview', update);
  root.addEventListener('change', event => {
    const input = event.target;
    if (['config.require_staff', 'config.require_rules'].includes(input.name)) syncMode();
    if (input.name === 'panel_key') { flush(); loadPanel(input.value); preview(); return; }
    if (input.dataset.welcomeUpload !== undefined) {
      const file = input.files[0]; if (!file) return;
      flush();
      const kind = input.dataset.welcomeUpload, panel = selectedPanel, data = new FormData(); data.set('image', file);
      fetch(root.dataset.base + '/image', {method: 'POST', body: data}).then(async response => {
        const result = await response.json(); if (!response.ok) throw new Error(result.error);
        config.panels[panel][kind === 'footer_icon' ? 'footer_icon' : 'appearance'] = kind === 'footer_icon'
          ? result.image : {...config.panels[panel].appearance, [kind]: result.image};
        if (kind !== 'footer_icon') config.panels[panel][kind + '_mode'] = 'custom';
        if (selectedPanel === panel) { loadPanel(panel); update(); }
      }).catch(error => message(error.message, true));
      return;
    }
    if (input.matches('[data-saved-colors]') && input.value) {
      root.querySelector('[name="panel.appearance.text_color"]').value = input.value;
    }
    update();
  });
  root.addEventListener('click', event => {
    const button = event.target.closest('button'); if (!button) return;
    if (button.dataset.step !== undefined) go(Number(button.dataset.step));
    else if (button.hasAttribute('data-previous')) go(Math.max(0, step - 1));
    else if (button.hasAttribute('data-continue')) go(Math.min(4, step + 1));
    else if (button.dataset.welcomeEditPanel) {
      flush(); const targetPicker = root.querySelector('[name="panel_key"]');
      targetPicker.value = button.dataset.welcomeEditPanel; loadPanel(targetPicker.value); go(3);
    }
    else if (button.dataset.welcomeAction) save(button.dataset.welcomeAction);
    else if (button.hasAttribute('data-add-question')) {
      const values = [...root.querySelectorAll('[data-question]')].map(input => input.value);
      if (values.length < 5) { values.push(''); questions(values); update(); }
    } else if (button.dataset.removeQuestion !== undefined) {
      const values = [...root.querySelectorAll('[data-question]')].map(input => input.value);
      values.splice(Number(button.dataset.removeQuestion), 1); questions(values); update();
    } else if (button.hasAttribute('data-add-section')) {
      flush(); const sections = config.panels[selectedPanel].appearance.sections;
      if (sections.length >= 5) return message('Use up to five custom sections.', true);
      sections.push({heading: '', body: ''}); customSections(); update();
    } else if (button.dataset.removeSection !== undefined) {
      flush(); config.panels[selectedPanel].appearance.sections.splice(Number(button.dataset.removeSection), 1); customSections(); update();
    } else if (button.hasAttribute('data-save-color')) {
      const name = root.querySelector('[name="color_name"]').value.trim(), color = root.querySelector('[name="color_value"]').value.trim();
      if (!name || !/^#?[0-9a-f]{6}$/i.test(color)) return message('Enter a color name and six-digit HEX color.', true);
      config.panels[selectedPanel].appearance.saved_colors[name] = color.replace('#', '').toUpperCase();
      root.querySelector('[data-saved-colors]').add(new Option(name, color)); update();
    } else if (button.dataset.welcomeRemoveImage !== undefined) {
      flush(); const kind = button.dataset.welcomeRemoveImage;
      config.panels[selectedPanel].appearance[kind] = null; config.panels[selectedPanel][kind + '_mode'] = 'none'; loadPanel(selectedPanel); update();
    }
  });
  form.addEventListener('submit', event => { event.preventDefault(); save(event.submitter?.value || 'save'); });
  window.addEventListener('beforeunload', event => { if (dirty) { event.preventDefault(); event.returnValue = ''; } });
  questions(); loadPanel(selectedPanel); go(0);
})();
