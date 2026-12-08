// Small browser side helpers for the resolver page.
// Mostly handles modals, delete confirmations and one search refresh behaviour.
// Kept plain JS since there isnt really enough here to need a framework.

document.addEventListener("DOMContentLoaded", () => {
  // Buttons only need the modal id in data-open-modal, this avoids seperate JS
  // code for every resolver edit dialog.
  document.querySelectorAll("[data-open-modal]").forEach((button) => {
    button.addEventListener("click", () => {
      const dialog = document.getElementById(button.dataset.openModal);
      if (dialog && typeof dialog.showModal === "function") dialog.showModal();
    });
  });

  // Close buttons dont need to know their dialog id, closest() finds the parent.
  document.querySelectorAll("[data-close-modal]").forEach((button) => {
    button.addEventListener("click", () => {
      const dialog = button.closest("dialog");
      if (dialog) dialog.close();
    });
  });

  // Clicking the dark backdrop closes a dialog too. Clicks inside the card
  // bubble up as well, so only close when the dialog itself was the target.
  document.querySelectorAll("dialog.modal").forEach((dialog) => {
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) dialog.close();
    });
  });

  // Delete forms carry the confirmation text in HTML. Easy to reuse if more
  // destructive buttons are added some day.
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  // Keep the search result on screen, but remove q from the address bar.
  // On F5/refresh, the page therefore loads all resolver groups again.
  // URL() is easier/safer than manually cutting ?q= from the string.
  const url = new URL(window.location.href);
  if (url.searchParams.has("q")) {
    url.searchParams.delete("q");
    // replaceState changes the visible URL only, it does not reload the page.
    window.history.replaceState({}, "", url.pathname + url.search);
  }
});
