const link = document.querySelector("#dashboard-url");
const copyButton = document.querySelector("#copy-link");
const copyStatus = document.querySelector("#copy-status");

copyButton.hidden = false;
copyButton.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(link.value);
    copyStatus.textContent = "Link copied.";
  } catch {
    link.focus();
    link.select();
    copyStatus.textContent = "Copy the selected link from the field.";
  }
});
