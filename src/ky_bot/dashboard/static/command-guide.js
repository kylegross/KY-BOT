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
      field.closest("label").hidden = !fields[prizeType.value].includes(name);
    }
  };
  prizeType.addEventListener("change", update);
  update();
}
