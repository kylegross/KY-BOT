function openLinkedCommandGroup() {
  const target = document.getElementById(window.location.hash.slice(1));
  if (target?.matches("details.guide-card") && !target.open) {
    target.open = true;
    target.scrollIntoView();
  }
}

openLinkedCommandGroup();
window.addEventListener("hashchange", openLinkedCommandGroup);

for (const marker of document.querySelectorAll('input[name="action"][value="prize"]')) {
  const form = marker.form;
  const kind = form.elements.namedItem("kind");
  const update = () => {
    for (const group of form.querySelectorAll("[data-prize-for]")) {
      group.hidden = !group.dataset.prizeFor.split(" ").includes(kind.value);
      for (const field of group.querySelectorAll("input,select,textarea")) field.disabled = group.hidden;
    }
  };
  kind.addEventListener("change", update);
  update();
}

for (const picker of document.querySelectorAll("[data-channel-picker]")) {
  const categories = picker.querySelector("[data-channel-categories]");
  const channels = picker.querySelector("[data-category-channels]");
  const groups = [...channels.querySelectorAll("optgroup")];
  const update = () => {
    const visible = new Set([...categories.selectedOptions].map(option => option.value));
    for (const group of groups) {
      const included = visible.has(group.dataset.category);
      group.hidden = !included;
      group.disabled = !included;
      if (!included) {
        for (const option of group.querySelectorAll("option:checked")) option.selected = false;
      }
    }
    if (!channels.multiple && channels.selectedIndex < 0) channels.value = "";
  };
  picker.querySelector("[data-category-control]").hidden = false;
  categories.addEventListener("change", () => {
    update();
    channels.dispatchEvent(new Event("change", { bubbles: true }));
  });
  update();
}

for (const section of document.querySelectorAll("[data-log-sources]")) {
  const source = section.querySelector("[data-category-channels]");
  const cards = section.querySelectorAll("[data-source-card]");
  const update = () => {
    for (const card of cards) card.hidden = card.dataset.sourceCard !== source.value;
  };
  source.addEventListener("change", update);
  update();
}

function initReactionRules(root) {
  const filter = root.querySelector("[data-rule-filter]");
  if (!filter) return;
  const listing = filter.closest("article");
  const checkbox = filter.querySelector("input");
  checkbox.addEventListener("change", () => {
    for (const group of listing.querySelectorAll("details")) {
      const rules = [...group.querySelectorAll("li")];
      for (const rule of rules) rule.hidden = checkbox.checked && !rule.hasAttribute("data-selected-rule");
      group.hidden = rules.every(rule => rule.hidden);
    }
    listing.querySelector("[data-selected-empty]").hidden =
      !checkbox.checked || Boolean(listing.querySelector("[data-selected-rule]"));
  });
  filter.hidden = false;
}

function initReactionEditor(root) {
  const browser = root.querySelector("[data-reaction-emojis]");
  if (!browser || !browser.closest("form")) return;
  const form = browser.closest("form");
  const input = form.elements.namedItem("emojis");
  const group = browser.querySelector("[data-emoji-group]");
  const search = browser.querySelector("[data-emoji-search]");
  const choice = browser.querySelector("[data-emoji-choice]");
  const selectedLabel = choice.querySelector("summary");
  const optionsPanel = choice.querySelector(".emoji-options");
  const hoverPreview = browser.querySelector("[data-emoji-hover-preview]");
  let selectedEmoji;
  let orderIndex = -1;
  const order = browser.querySelector("[data-emoji-order]");
  const add = browser.querySelector("[data-emoji-add]");
  const status = browser.querySelector("[data-emoji-status]");
  const moves = [...browser.querySelectorAll("[data-emoji-move]")];
  const catalog = [...browser.querySelector("template").content.querySelectorAll("option")];
  const sources = [...browser.querySelectorAll("[data-emoji-source]")];
  const segmenter = new Intl.Segmenter();
  const tokens = () => (input.value.match(/<a?:\w+:\d+>|:\w+:|[^\s,<>:]+|[^\s,]/gu) || [])
    .flatMap(token => /^(?:<a?:\w+:\d+>|:\w+:)$/.test(token)
      ? [token] : Array.from(segmenter.segment(token), part => part.segment));
  const key = value => value.match(/^<a?:\w+:(\d+)>$/)?.[1] || value.replace(/\uFE0F/gu, "");
  const emojiIcon = value => {
    const custom = value.match(/^<(a?):\w+:(\d+)>$/);
    const icon = document.createElement(custom ? "img" : "span");
    icon.className = "emoji-option-icon";
    if (custom) {
      const extension = custom[1] ? "gif" : "webp";
      icon.src = `https://cdn.discordapp.com/emojis/${custom[2]}.${extension}?size=64`;
      icon.alt = "";
      icon.loading = "lazy";
    } else {
      icon.textContent = value;
      icon.setAttribute("aria-hidden", "true");
    }
    return icon;
  };
  const emojiLabel = (value, name) => {
    const label = document.createElement("span");
    label.className = "emoji-option-label";
    const divider = document.createElement("span");
    divider.textContent = "|";
    divider.setAttribute("aria-hidden", "true");
    label.append(emojiIcon(value), divider, name);
    return label;
  };
  const updateButtons = () => {
    const length = order.children.length;
    for (const button of moves) {
      const delta = Number(button.dataset.emojiMove);
      button.disabled = orderIndex < 0 || orderIndex + delta < 0 || orderIndex + delta >= length;
    }
    add.disabled = !selectedEmoji || length >= 20;
  };
  const selectEmoji = option => {
    selectedEmoji = option;
    selectedLabel.replaceChildren(
      option ? emojiLabel(option.value, option.textContent) : "No matching usable emojis"
    );
    hoverPreview.hidden = true;
    updateButtons();
  };
  const updateCatalog = () => {
    const query = search.value.trim().toLowerCase();
    const used = new Set(tokens().map(key));
    const matches = catalog.filter(option =>
      (!group.value || option.dataset.group === group.value) &&
      (option.textContent.toLowerCase().includes(query) || option.value.includes(query)) &&
      !used.has(key(option.value))
    );
    optionsPanel.replaceChildren();
    for (const [label, server] of [["Server emojis", true], ["Standard emojis", false]]) {
      const options = matches.filter(option => (option.dataset.group === "Server") === server);
      if (!options.length) continue;
      const heading = document.createElement("p");
      heading.textContent = label;
      optionsPanel.append(heading);
      for (const option of options) {
        const row = document.createElement("button");
        row.type = "button";
        row.disabled = option.disabled;
        row.append(emojiLabel(option.value, option.textContent));
        const showPreview = () => {
          hoverPreview.replaceChildren(emojiIcon(option.value));
          hoverPreview.hidden = false;
        };
        const hidePreview = () => { hoverPreview.hidden = true; };
        row.addEventListener("pointerenter", showPreview);
        row.addEventListener("pointerleave", hidePreview);
        row.addEventListener("focus", showPreview);
        row.addEventListener("blur", hidePreview);
        row.addEventListener("click", () => {
          selectEmoji(option);
          choice.open = false;
          selectedLabel.focus();
        });
        optionsPanel.append(row);
      }
    }
    selectEmoji(matches.includes(selectedEmoji) ? selectedEmoji : matches.find(item => !item.disabled));
    for (const source of sources) {
      source.setAttribute("aria-pressed", String(source.dataset.emojiSource === group.value));
    }
    updateButtons();
  };
  const catalogByKey = new Map(catalog.map(option => [key(option.value), option]));
  const serverByName = new Map(catalog.filter(option => option.dataset.group === "Server")
    .map(option => [option.textContent, option]));
  const selectOrder = index => {
    orderIndex = Math.min(Math.max(0, index), order.children.length - 1);
    for (const [i, row] of Array.from(order.children).entries()) {
      row.setAttribute("aria-pressed", String(i === orderIndex));
    }
    updateButtons();
  };
  const updateOrder = () => {
    const rows = tokens().map((emoji, index) => {
      const alias = emoji.match(/^:(\w+):$/)?.[1];
      const customName = emoji.match(/^<a?:(\w+):\d+>$/)?.[1];
      const known = alias ? serverByName.get(alias) : catalogByKey.get(key(emoji));
      const row = document.createElement("button");
      row.type = "button";
      row.append(emojiLabel(known?.value ?? emoji, known?.textContent ?? customName ?? alias ?? emoji));
      row.addEventListener("click", () => selectOrder(index));
      return row;
    });
    order.replaceChildren(...rows);
    selectOrder(orderIndex);
    updateCatalog();
  };
  const write = (values, index) => {
    input.value = values.join(" ");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    selectOrder(index);
  };
  group.addEventListener("change", updateCatalog);
  choice.addEventListener("keydown", event => {
    if (event.key === "Escape" && choice.open) {
      event.preventDefault();
      choice.open = false;
      selectedLabel.focus();
    }
  });
  choice.addEventListener("toggle", () => {
    if (!choice.open) hoverPreview.hidden = true;
  });
  for (const source of sources) {
    source.addEventListener("click", () => {
      group.value = source.dataset.emojiSource;
      search.value = "";
      updateCatalog();
    });
  }
  search.addEventListener("input", updateCatalog);
  input.addEventListener("input", () => updateOrder());
  add.addEventListener("click", () => {
    const values = tokens();
    if (!selectedEmoji || values.length >= 20) return;
    const value = selectedEmoji.value;
    write([...values, value], values.length);
    status.textContent = `Added ${value}.`;
  });
  for (const button of moves) {
    button.addEventListener("click", () => {
      const values = tokens();
      const index = orderIndex;
      const delta = Number(button.dataset.emojiMove);
      const value = values[index];
      values.splice(index, 1);
      if (delta) values.splice(index + delta, 0, value);
      write(values, index + delta);
      status.textContent = delta ? `Moved ${value}.` : `Removed ${value}.`;
    });
  }
  updateOrder();
  browser.hidden = false;

  const review = form.querySelector("[data-reaction-review]");
  const summary = review.querySelector("p");
  const save = form.querySelector('button[type="submit"]');
  save.hidden = true;
  review.hidden = false;
  form.addEventListener("input", () => {
    summary.textContent = "";
    save.hidden = true;
  });
  review.querySelector("button").addEventListener("click", () => {
    if (!form.reportValidity()) return;
    let triggers = [...form.querySelectorAll('[name="content"]:checked')];
    if (!triggers.length) {
      summary.textContent = "Choose at least one trigger.";
      return;
    }
    if (triggers.some(item => item.value === "all")) {
      triggers = triggers.filter(item => item.value === "all");
    }
    const labels = items => items.map(item => item.parentElement.textContent.trim()).join(", ");
    const filters = [...form.querySelectorAll('[name="bots"]:checked, [name="webhooks"]:checked, [name="threads"]:checked')];
    const destinations = [...form.querySelectorAll('[name="channel"]')].map(item => item.dataset.channelName);
    summary.textContent = `${input.value.trim()} · ${labels(triggers)} · ${labels(filters) || "No optional filters"} · ${destinations.join(", ")}. Applies to new posts.`;
    save.hidden = false;
  });
}

const reactionPicker = document.querySelector("[data-reaction-channels]");
if (reactionPicker) {
  let listing = document.querySelector("[data-reaction-list]");
  let editor = document.querySelector("[data-reaction-editor]");
  let pending;
  const channels = reactionPicker.querySelector("[data-category-channels]");
  const clear = reactionPicker.querySelector("[data-clear-reactions]");
  initReactionRules(listing);
  initReactionEditor(editor);
  const refresh = async () => {
    pending?.abort();
    const controller = new AbortController();
    pending = controller;
    const url = new URL(location.href);
    url.search = new URLSearchParams(new FormData(reactionPicker)).toString();
    editor.inert = true;
    editor.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(url, {signal: controller.signal});
      if (!response.ok) throw new Error("Could not load the selected channels.");
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      if (controller.signal.aborted) return;
      const nextListing = page.querySelector("[data-reaction-list]");
      const nextEditor = page.querySelector("[data-reaction-editor]");
      if (!nextListing || !nextEditor) throw new Error("AutoReact editor is unavailable.");
      listing.replaceWith(nextListing);
      editor.replaceWith(nextEditor);
      listing = nextListing;
      editor = nextEditor;
      history.replaceState(null, "", url);
      initReactionRules(listing);
      initReactionEditor(editor);
    } catch (error) {
      if (!controller.signal.aborted) location.assign(url);
    }
  };
  channels.addEventListener("change", () => {
    const url = new URL(location.href);
    const selected = new URLSearchParams(new FormData(reactionPicker)).getAll("channel");
    if (selected.join(",") !== url.searchParams.getAll("channel").join(",") || editor.inert) {
      refresh();
    }
  });
  reactionPicker.addEventListener("submit", event => {
    event.preventDefault();
    refresh();
  });
  clear.addEventListener("click", event => {
    event.preventDefault();
    reactionPicker.reset();
    for (const item of reactionPicker.querySelectorAll("option")) item.selected = false;
    reactionPicker.querySelector("[data-channel-categories]").dispatchEvent(new Event("change"));
  });
}

function hsvToHex(hue, saturation, brightness) {
  const value = brightness / 100;
  const chroma = value * saturation / 100;
  const middle = chroma * (1 - Math.abs((hue / 60) % 2 - 1));
  const channels = [
    [chroma, middle, 0], [middle, chroma, 0], [0, chroma, middle],
    [0, middle, chroma], [middle, 0, chroma], [chroma, 0, middle],
  ][Math.floor(hue / 60)];
  return "#" + channels.map(channel => {
    return Math.round((channel + value - chroma) * 255).toString(16).padStart(2, "0");
  }).join("").toUpperCase();
}

function initializeColorFields(scope = document) {
for (const field of scope.querySelectorAll("[data-color-field]")) {
  if (field.dataset.colorInitialized) continue;
  field.dataset.colorInitialized = "true";
  const wheel = field.querySelector("[data-color-wheel]");
  const popover = field.querySelector("[data-color-popover]");
  const hex = field.querySelector("[data-hex]");
  const hue = field.querySelector("[data-hue]");
  const saturation = field.querySelector("[data-saturation]");
  const brightness = field.querySelector("[data-brightness]");
  const palette = field.hasAttribute("data-use-palette") ? hex.form.elements.namedItem("palette") : null;
  const paint = () => {
    const angle = Number(hue.value) * Math.PI / 180;
    const radius = Number(saturation.value) / 2;
    wheel.style.setProperty("--wheel-x", (50 + radius * Math.cos(angle)) + "%");
    wheel.style.setProperty("--wheel-y", (50 + radius * Math.sin(angle)) + "%");
    wheel.style.setProperty("--wheel-shade", 1 - Number(brightness.value) / 100);
    field.style.setProperty("--selected-color", hsvToHex(+hue.value, +saturation.value, +brightness.value));
  };
  const readHex = (value = hex.value) => {
    if (!/^#?[0-9a-f]{6}$/i.test(value)) return false;
    const [red, green, blue] = value.replace(/^#/, "").match(/../g).map(byte => parseInt(byte, 16));
    const max = Math.max(red, green, blue);
    const delta = max - Math.min(red, green, blue);
    if (delta) {
      const sector = max === red ? (green - blue) / delta :
        max === green ? (blue - red) / delta + 2 : (red - green) / delta + 4;
      hue.value = Math.round((sector * 60 + 360) % 360) % 360;
    }
    saturation.value = max ? Math.round(100 * delta / max) : 0;
    brightness.value = Math.round(100 * max / 255);
    paint();
    return true;
  };
  const writeHex = () => {
    hex.value = hsvToHex(+hue.value, +saturation.value, +brightness.value);
    if (palette) palette.value = "custom";
    paint();
    hex.dispatchEvent(new Event("accent-preview", {bubbles: true}));
  };
  const point = event => {
    const rect = wheel.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width * 2 - 1;
    const y = (event.clientY - rect.top) / rect.height * 2 - 1;
    hue.value = Math.round((Math.atan2(y, x) * 180 / Math.PI + 360) % 360) % 360;
    saturation.value = Math.min(100, Math.round(Math.hypot(x, y) * 100));
    writeHex();
  };
  wheel.addEventListener("pointerdown", event => {
    if (!event.isPrimary || event.button !== 0) return;
    wheel.setPointerCapture(event.pointerId);
    point(event);
    popover.hidden = false;
  });
  wheel.addEventListener("pointermove", event => {
    if (wheel.hasPointerCapture(event.pointerId)) point(event);
  });
  wheel.addEventListener("lostpointercapture", () => {
    popover.hidden = true;
  });
  for (const control of [hue, saturation, brightness]) {
    control.addEventListener("input", writeHex);
  }
  hex.addEventListener("input", () => {
    if (readHex() && palette) palette.value = "custom";
  });
  palette?.addEventListener("change", () => {
    if (palette.value !== "custom") {
      hex.value = palette.value;
      readHex();
    }
  });
  readHex();
  field.addEventListener("color-preview", event => readHex(event.detail));
  for (const visual of field.querySelectorAll("[data-color-visual]")) visual.hidden = false;
}
}
initializeColorFields();
document.addEventListener("welcome:panel-loaded", event => initializeColorFields(event.target));

function initializePalettePanels(scope = document) {
  for (const panel of scope.querySelectorAll("[data-shared-palette]")) {
    if (panel.dataset.initialized) continue;
    panel.dataset.initialized = "true";
    const editors = [...panel.querySelectorAll("[data-palette-editor]")];
    const swatches = [...panel.querySelectorAll("[data-palette-swatch]")];
    const choose = key => {
      for (const editor of editors) editor.hidden = editor.dataset.paletteEditor !== key;
      for (const swatch of swatches) swatch.setAttribute("aria-pressed", String(swatch.dataset.paletteSwatch === key));
    };
    const update = () => {
      const values = Object.fromEntries(editors.map(editor => [editor.dataset.paletteEditor, editor.querySelector('[data-hex]').value]));
      const valid = value => /^#?[0-9a-f]{6}$/i.test(value || '');
      const base = valid(values.base) ? '#' + values.base.replace('#', '') : '#D6E2F3';
      const rgb = base.slice(1).match(/../g).map(c => parseInt(c, 16));
      const hex = parts => '#' + parts.map(v => Math.round(v).toString(16).padStart(2, '0')).join('').toUpperCase();
      const max = Math.max(...rgb), delta = max - Math.min(...rgb);
      const hue = !delta ? 0 : max === rgb[0] ? (rgb[1]-rgb[2])/delta : max === rgb[1] ? (rgb[2]-rgb[0])/delta+2 : (rgb[0]-rgb[1])/delta+4;
      const automatic = {base, highlight:hex(rgb.map(v=>v*.18+255*.82)), shadow:hex(rgb.map(v=>v*.16)),
        accent:hsvToHex((hue*60+46.8+360)%360,Math.max(25,max?75*delta/max:0),Math.max(85,max*100/255))};
      for (const editor of editors) {
        const key = editor.dataset.paletteEditor;
        const color = valid(values[key]) ? '#' + values[key].replace('#','') : automatic[key];
        const swatch = swatches.find(item => item.dataset.paletteSwatch === key);
        swatch.querySelector('i').style.backgroundColor = color;
        swatch.querySelector('span').textContent = values[key] || 'Automatic';
        const chip = panel.querySelector(`[data-preview-color="${key}"]`);
        chip.style.backgroundColor = color; chip.title = color;
        editor.querySelector('[data-color-field]').dispatchEvent(new CustomEvent('color-preview', {detail:color}));
      }
    };
    for (const swatch of swatches) swatch.addEventListener('click', () => choose(swatch.dataset.paletteSwatch));
    panel.addEventListener('input', update);
    panel.addEventListener('accent-preview', update);
    choose('base'); update();
    panel.classList.add('contest-palette-ready');
    panel.querySelector('[data-contest-swatches]').hidden = false;
    panel.querySelector('[data-palette-colors]').hidden = false;
  }
}
initializePalettePanels();
document.addEventListener('welcome:panel-loaded', event => initializePalettePanels(event.target));

for (const picker of document.querySelectorAll("[data-contest-layouts]")) {
  const form = picker.closest("form");
  if (form.querySelector('[data-styling-editor]')) {
    const images=[...picker.querySelectorAll('[data-layout-preview]')];
    const status=document.createElement('p');status.dataset.designStatus='';status.setAttribute('role','status');
    const actions=document.createElement('div');actions.className='setting-actions';
    const preview=document.createElement('button');preview.type='button';preview.className='button';preview.textContent='Preview all styles';actions.append(preview);picker.after(actions,status);
    // Capture the destination before preview images are replaced with local image data.
    const previewURL=new URL('styles',images[0].src);
    let revision=0;
    form.addEventListener('input',()=>revision++);
    form.addEventListener('change',()=>revision++);
    const dialog=document.createElement('dialog');dialog.className='contest-enlarged-preview';
    dialog.setAttribute('aria-label','Enlarged leaderboard preview');
    const enlarged=document.createElement('img'),close=document.createElement('button');
    close.type='button';close.className='button';close.textContent='Close preview';
    close.addEventListener('click',()=>dialog.close());dialog.append(enlarged,close);picker.append(dialog);
    for(const image of images){
      const open=event=>{event.preventDefault();enlarged.src=image.src;enlarged.alt=image.alt;dialog.showModal();};
      image.addEventListener('click',open);image.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' ')open(event);});
    }
    preview.addEventListener('click',async()=>{
      const version=revision;
      preview.disabled=true;status.textContent='Rendering previews…';
      try{const response=await fetch(previewURL,{method:'POST',body:new FormData(form)});const result=await response.json();if(!response.ok)throw Error(result.error||'Could not render previews.');if(version!==revision){status.textContent='Colors changed. Preview again to see your latest design.';return;}for(const image of images)image.src='data:image/png;base64,'+result[image.dataset.layoutPreview];status.textContent='Preview updated. Save to keep your changes.';}catch(error){status.textContent=error.message;}finally{preview.disabled=false;}
    });
    continue;
  }
  const palette = form.elements.namedItem("palette");
  const custom = form.querySelector("[data-custom-palette]");
  const swatches = [...custom.querySelectorAll("[data-palette-swatch]")];
  const editors = [...custom.querySelectorAll("[data-palette-editor]")];
  const preview = form.querySelector("[data-preview-contest]");
  const status = form.querySelector("[data-design-status]");
  const colors = [...form.querySelectorAll("[data-preview-color]")];
  const nameDialog = form.querySelector("[data-name-palette]");
  const paletteName = form.elements.namedItem("palette_name");
  const confirmName = nameDialog.querySelector("[data-confirm-name]");
  const images = [...picker.querySelectorAll("[data-layout-preview]")];
  const previewURL = new URL("styles", images[0].src);
  const select = key => {
    for (const editor of editors) editor.hidden = editor.dataset.paletteEditor !== key;
    for (const swatch of swatches) {
      swatch.setAttribute("aria-pressed", String(swatch.dataset.paletteSwatch === key));
    }
  };
  const updatePalette = () => {
    const isCustom = palette.value === "custom";
    custom.classList.toggle("contest-preset", !isCustom);
    const values = {};
    for (const swatch of swatches) {
      const key = swatch.dataset.paletteSwatch;
      const value = form.elements.namedItem("metallic_" + key).value;
      const hex = /^#?[0-9a-f]{6}$/i.test(value) ? "#" + value.replace(/^#/, "") : "";
      values[key] = hex;
      swatch.querySelector("span").textContent = hex || "Automatic";
    }
    if (!isCustom) {
      const named = palette.selectedOptions[0]?.dataset.metallic;
      Object.assign(values, named ? JSON.parse(named) : {
        base: palette.value, highlight: "", shadow: "", accent: "",
      });
    }
    const base = values.base || "#D6E2F3";
    const rgb = base.slice(1).match(/../g).map(channel => parseInt(channel, 16));
    const toHex = parts => "#" + parts.map(value => Math.round(value).toString(16).padStart(2, "0")).join("").toUpperCase();
    const [red, green, blue] = rgb;
    const max = Math.max(...rgb);
    const delta = max - Math.min(...rgb);
    const hue = !delta ? 0 : max === red ? (green - blue) / delta
      : max === green ? (blue - red) / delta + 2 : (red - green) / delta + 4;
    const automatic = {
      base,
      highlight: toHex(rgb.map(value => value * 0.18 + 255 * 0.82)),
      shadow: toHex(rgb.map(value => value * 0.16)),
      accent: hsvToHex((hue * 60 + 46.8 + 360) % 360,
        Math.max(25, max ? 75 * delta / max : 0), Math.max(85, max * 100 / 255)),
    };
    for (const chip of colors) {
      const color = values[chip.dataset.previewColor] || automatic[chip.dataset.previewColor];
      chip.style.backgroundColor = color;
      chip.title = color;
    }
    for (const swatch of swatches) {
      const key = swatch.dataset.paletteSwatch;
      swatch.querySelector("i").style.backgroundColor = values[key] || automatic[key];
      form.elements.namedItem("metallic_" + key).closest("[data-color-field]")
        .dispatchEvent(new CustomEvent("color-preview", {detail: values[key] || automatic[key]}));
    }
  };
  let revision = 0;
  const changed = () => {
    revision += 1;
    updatePalette();
    status.textContent = "Preview to see your changes.";
  };
  for (const swatch of swatches) {
    swatch.addEventListener("click", () => select(swatch.dataset.paletteSwatch));
  }
  form.addEventListener("input", changed);
  palette.addEventListener("change", changed);
  form.addEventListener("accent-preview", changed);
  form.addEventListener("submit", event => {
    if (nameDialog.open) {
      event.preventDefault();
      confirmName.click();
      return;
    }
    if (palette.value !== "custom" || paletteName.value.trim()) return;
    event.preventDefault();
    nameDialog.showModal();
    paletteName.focus();
  });
  const clearName = () => {
    paletteName.value = "";
    paletteName.setCustomValidity("");
  };
  nameDialog.querySelector("[data-cancel-name]").addEventListener("click", () => {
    clearName();
    nameDialog.close();
  });
  nameDialog.addEventListener("cancel", clearName);
  confirmName.addEventListener("click", () => {
    if (!paletteName.value.trim()) {
      paletteName.setCustomValidity("Enter a palette name.");
      paletteName.reportValidity();
      return;
    }
    nameDialog.close();
    form.requestSubmit();
  });
  paletteName.addEventListener("input", () => paletteName.setCustomValidity(""));
  preview.addEventListener("click", async () => {
    const version = revision;
    preview.disabled = true;
    status.textContent = "Rendering previews…";
    try {
      const response = await fetch(previewURL, {method: "POST", body: new FormData(form)});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not render the previews.");
      if (version !== revision) return;
      for (const image of images) image.src = "data:image/png;base64," + result[image.dataset.layoutPreview];
      status.textContent = "Preview updated. Save to keep the design.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      preview.disabled = false;
    }
  });
  const dialog = document.createElement("dialog");
  dialog.className = "contest-enlarged-preview";
  dialog.setAttribute("aria-label", "Enlarged leaderboard preview");
  const enlarged = document.createElement("img");
  const close = document.createElement("button");
  close.type = "button";
  close.className = "button";
  close.textContent = "Close preview";
  close.addEventListener("click", () => dialog.close());
  dialog.append(enlarged, close);
  picker.append(dialog);
  for (const image of images) {
    const open = event => {
      event.preventDefault();
      enlarged.src = image.src;
      enlarged.alt = image.alt;
      dialog.showModal();
    };
    image.addEventListener("click", open);
    image.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") open(event);
    });
  }
  select("base");
  updatePalette();
  custom.classList.add("contest-palette-ready");
  custom.querySelector("[data-contest-swatches]").hidden = false;
  form.querySelector("[data-palette-colors]").hidden = false;
  preview.hidden = false;
}

// A settings POST reloads the page. Restore the editor instead of returning to the masthead.
const colorPage = document.querySelector("main#configuration:has([data-color-field])");
if (colorPage) {
  const colorForms = [...colorPage.querySelectorAll("form:has([data-color-field])")];
  const key = "ky-color-editor:" + location.pathname;
  const editorFor = form => form.querySelector("[data-contest-palette]") || form;
  const detailsByLabel = () => {
    const counts = new Map();
    return [...colorPage.querySelectorAll("details")].map(details => {
      const label = details.querySelector(":scope > summary")?.textContent.trim();
      const index = counts.get(label) || 0;
      counts.set(label, index + 1);
      return [JSON.stringify([label, index]), details];
    });
  };
  colorPage.addEventListener("submit", event => {
    if (event.defaultPrevented || !colorForms.includes(event.target)) return;
    const form = event.target;
    const editor = editorFor(form);
    try {
      sessionStorage.setItem(key, JSON.stringify({
        form: colorForms.indexOf(form),
        top: Math.max(16, editor.getBoundingClientRect().top),
        details: detailsByLabel().map(([label, details]) => [label, details.open]),
      }));
    } catch {
      // The normal form submission still works when session storage is unavailable.
    }
  });
  try {
    const saved = JSON.parse(sessionStorage.getItem(key));
    sessionStorage.removeItem(key);
    const form = saved && colorForms[saved.form];
    const notice = colorPage.querySelector(".settings-notice");
    if (form && notice) {
      const openStates = new Map(saved.details);
      for (const [label, details] of detailsByLabel()) {
        if (openStates.has(label)) details.open = openStates.get(label);
      }
      const editor = editorFor(form);
      if (editor !== form) form.querySelector("[data-design-status]").textContent = notice.textContent;
      requestAnimationFrame(() => {
        window.scrollBy(0, editor.getBoundingClientRect().top - saved.top);
      });
    }
  } catch {
    // The server-rendered settings and save notice remain available.
  }
}
