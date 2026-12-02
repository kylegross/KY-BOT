"use strict";

// Progressive enhancement: all fields remain usable without JavaScript.
document.querySelectorAll("[data-role-scope-picker]").forEach((picker) => {
  const form = picker.closest("form");
  const update = () => {
    form.querySelectorAll("[data-role-scope-target]").forEach((group) => {
      group.hidden = group.dataset.roleScopeTarget !== picker.value;
    });
  };
  picker.addEventListener("change", update);
  update();
});
