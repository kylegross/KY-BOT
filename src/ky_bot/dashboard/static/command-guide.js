function openLinkedCommandGroup() {
  const target = document.getElementById(window.location.hash.slice(1));
  if (target?.matches("details.guide-card") && !target.open) {
    target.open = true;
    target.scrollIntoView();
  }
}

openLinkedCommandGroup();
window.addEventListener("hashchange", openLinkedCommandGroup);
