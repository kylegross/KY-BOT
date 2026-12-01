function openLinkedCommandGroup() {
  const target = document.getElementById(window.location.hash.slice(1));
  if (target?.matches("details.guide-card") && !target.open) {
    target.open = true;
    target.scrollIntoView();
  }
}

openLinkedCommandGroup();
window.addEventListener("hashchange", openLinkedCommandGroup);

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
