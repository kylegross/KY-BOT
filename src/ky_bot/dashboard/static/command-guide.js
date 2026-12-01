function openLinkedCommandGroup() {
  const target = document.getElementById(window.location.hash.slice(1));
  if (target?.matches("details.guide-card") && !target.open) {
    target.open = true;
    target.scrollIntoView();
  }
}

openLinkedCommandGroup();
window.addEventListener("hashchange", openLinkedCommandGroup);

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

for (const filter of document.querySelectorAll("[data-rule-filter]")) {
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

for (const browser of document.querySelectorAll("[data-reaction-emojis]")) {
  const form = browser.closest("form");
  const input = form.elements.namedItem("emojis");
  const group = browser.querySelector("[data-emoji-group]");
  const search = browser.querySelector("[data-emoji-search]");
  const choice = browser.querySelector("[data-emoji-choice]");
  const order = browser.querySelector("[data-emoji-order]");
  const add = browser.querySelector("[data-emoji-add]");
  const status = browser.querySelector("[data-emoji-status]");
  const moves = [...browser.querySelectorAll("[data-emoji-move]")];
  const catalog = [...browser.querySelector("template").content.querySelectorAll("option")];
  const segmenter = new Intl.Segmenter();
  const tokens = () => (input.value.match(/<a?:\w+:\d+>|:\w+:|[^\s,<>:]+|[^\s,]/gu) || [])
    .flatMap(token => /^(?:<a?:\w+:\d+>|:\w+:)$/.test(token)
      ? [token] : Array.from(segmenter.segment(token), part => part.segment));
  const key = value => value.match(/^<a?:\w+:(\d+)>$/)?.[1] || value.replace(/\uFE0F/gu, "");
  const updateButtons = () => {
    const index = order.selectedIndex;
    for (const button of moves) {
      const delta = Number(button.dataset.emojiMove);
      button.disabled = index < 0 || index + delta < 0 || index + delta >= order.length;
    }
    add.disabled = !choice.value || order.length >= 20;
  };
  const updateCatalog = () => {
    const query = search.value.trim().toLowerCase();
    const used = new Set(tokens().map(key));
    const matches = catalog.filter(option =>
      (!group.value || option.dataset.group === group.value) &&
      option.textContent.toLowerCase().includes(query) && !used.has(key(option.value))
    );
    choice.replaceChildren(...matches.map(option => option.cloneNode(true)));
    if (!matches.length) choice.add(new Option("No matching emojis", ""));
    updateButtons();
  };
  const updateOrder = (index = order.selectedIndex) => {
    order.replaceChildren(...tokens().map((emoji, i) => new Option(`${i + 1}. ${emoji}`)));
    order.selectedIndex = Math.min(Math.max(0, index), order.length - 1);
    updateCatalog();
  };
  const write = (values, index) => {
    input.value = values.join(" ");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    order.selectedIndex = Math.min(index, order.length - 1);
    updateButtons();
  };
  group.addEventListener("change", updateCatalog);
  search.addEventListener("input", updateCatalog);
  order.addEventListener("change", updateButtons);
  input.addEventListener("input", () => updateOrder());
  add.addEventListener("click", () => {
    const values = tokens();
    if (!choice.value || values.length >= 20) return;
    const value = choice.value;
    write([...values, value], values.length);
    status.textContent = `Added ${value}.`;
  });
  for (const button of moves) {
    button.addEventListener("click", () => {
      const values = tokens();
      const index = order.selectedIndex;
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

for (const prizeType of document.querySelectorAll('form input[value="prize"][name="action"] ~ label select[name="kind"]')) {
  const fields = {
    xp: ["amount"],
    role: ["role"],
    gradient: ["role", "primary", "secondary"],
    custom: ["custom"],
  };
  const update = () => {
    for (const name of new Set(Object.values(fields).flat())) {
      const field = prizeType.form.elements.namedItem(name);
      (field.closest("[data-color-field]") || field.closest("label")).hidden =
        !fields[prizeType.value].includes(name);
    }
  };
  prizeType.addEventListener("change", update);
  update();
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

for (const field of document.querySelectorAll("[data-color-field]")) {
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
    field.style.setProperty("--selected-color", "#" + hex.value.replace(/^#/, ""));
  };
  const readHex = () => {
    if (!/^#?[0-9a-f]{6}$/i.test(hex.value)) return false;
    const [red, green, blue] = hex.value.replace(/^#/, "").match(/../g).map(byte => parseInt(byte, 16));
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
  for (const visual of field.querySelectorAll("[data-color-visual]")) visual.hidden = false;
}
