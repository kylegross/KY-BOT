"use strict";

(() => {
  const root = document.querySelector('[data-appearance-editor]');
  if (!root) return;
  const form = root.querySelector('form'), changed = new Set();
  const endpoint = new URL(form.getAttribute('action'), window.location.href).href;
  const status = root.querySelector('[data-appearance-status]');
  const tracked = new Set(['title','height','dim','footer_text','footer_content','framed','header_source','footer_source','styling']);
  let timer, sequence = 0, aborter, busy = false;
  const groups = JSON.parse(root.dataset.menuGroups);
  function menuGroup() {
    const group = form.elements.namedItem('_menu_group').value;
    const target = form.elements.namedItem('target');
    for (const option of target.options) {
      option.hidden = option.disabled = groups[option.value] !== group;
    }
    if (target.selectedOptions[0]?.disabled) target.value = [...target.options].find(o => !o.disabled)?.value || '';
  }
  form.elements.namedItem('_menu_group').addEventListener('change', () => {
    menuGroup();
    const group = form.elements.namedItem('_menu_group').value;
    form.elements.namedItem('replace').checked = group !== root.dataset.selectionGroup &&
      [group, root.dataset.selectionGroup].some(value => ['checklists','welcome'].includes(value));
  });
  function visibility() {
    for (const part of ['header','footer']) {
      const input = form.elements.namedItem(part+'_source');
      const upload = root.querySelector(`[data-appearance-upload="${part}"]`);
      if (upload && input) upload.hidden = input.value !== 'custom';
    }
    const content = form.elements.namedItem('footer_content');
    if (content) {
      root.querySelector('[data-footer-text]').hidden = content.value !== 'text';
      root.querySelector('[data-footer-icon]').hidden = content.value !== 'icon';
    }
  }
  const data = () => {
    form.elements.namedItem('changed').value = JSON.stringify([...changed]);
    return new FormData(form);
  };
  async function preview() {
    if (busy) return;
    const current = ++sequence;
    aborter?.abort(); aborter = new AbortController();
    status.textContent = 'Updating preview…';
    try {
      const response = await fetch(endpoint+'/preview', {method:'POST',body:data(),signal:aborter.signal});
      const result = await response.json();
      if (current !== sequence || busy) return;
      if (!response.ok) { status.textContent = result.error || 'The preview could not be updated.'; return; }
      root.querySelector('[data-appearance-preview]').innerHTML = result.html;
      status.textContent = 'Preview updated. Changes are not applied yet.';
    } catch (error) {
      if (error.name !== 'AbortError' && !busy) status.textContent = 'The preview could not be updated. Your edits are kept.';
    }
  }
  function change(event) {
    if (tracked.has(event.target.name)) changed.add(event.target.name);
    if (event.target.name?.startsWith('image_')) {
      const part = event.target.name.slice(6);
      if (part !== 'footer_icon') {
        form.elements.namedItem(part+'_source').value = 'custom';
        changed.add(part+'_source');
      } else {
        form.elements.namedItem('footer_content').value = 'icon'; changed.add('footer_content');
      }
    }
    visibility();
    if (tracked.has(event.target.name) || event.target.name?.startsWith('image_')) {
      clearTimeout(timer); timer = setTimeout(preview, 450);
    }
  }
  form.addEventListener('input', change);
  form.addEventListener('change', change);
  form.addEventListener('submit', async event => {
    event.preventDefault(); if (busy) return;
    clearTimeout(timer); ++sequence; aborter?.abort();
    const payload = data(), submitter = event.submitter;
    let action = submitter?.value || 'draft';
    if (submitter?.name === 'remove_target') { action = 'remove'; payload.set('target', submitter.value); }
    if (action === 'switch') payload.set('target', form.elements.namedItem('preview_target').value);
    payload.set('action', action);
    busy = true; status.textContent = 'Saving…';
    const controls = [...root.querySelectorAll('button')].filter(button => !button.disabled);
    controls.forEach(button => {button.disabled=true;});
    try {
      const response = await fetch(endpoint, {method:'POST',body:payload});
      if (response.redirected) { window.location.assign(response.url); return; }
      const result = await response.json();
      status.textContent = result.error || 'The changes could not be saved.';
    } catch (_) { status.textContent = 'The changes could not be saved. Your edits are kept; reload before retrying an apply.'; }
    finally { busy=false; controls.forEach(button => {button.disabled=false;}); }
  });
  // A preview switch saves the private draft before loading the selected menu's values.
  form.elements.namedItem('preview_target')?.addEventListener('change', () => {
    form.requestSubmit(root.querySelector('[data-switch-preview]'));
  });
  root.querySelector('[data-switch-preview]').hidden = true;
  menuGroup(); visibility();
})();
