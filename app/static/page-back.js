(() => {
  const revisionKey = "pharmastock.workspaceRevision";
  function workspaceRevision() {
    try {
      return Number(sessionStorage.getItem(revisionKey)) || 0;
    } catch {
      return 0;
    }
  }

  const revision = workspaceRevision();
  // A cached page may contain stale stock or order data after a detail form
  // changes it. Reload that page while keeping its history entry and filters.
  window.addEventListener("pageshow", (event) => {
    if (event.persisted && workspaceRevision() !== revision) location.reload();
  });

  const links = document.querySelectorAll("[data-page-back]");
  if (!links.length) return;

  document.addEventListener("submit", (event) => {
    if (event.defaultPrevented || event.target.method !== "post") return;
    try {
      sessionStorage.setItem(revisionKey, String(workspaceRevision() + 1));
    } catch {
      // History navigation still works when storage is disabled.
    }
  });

  const workspace = new URL(links[0].href).pathname;

  function isWorkspacePage(url) {
    return (
      url.origin === location.origin &&
      (url.pathname === workspace || url.pathname.startsWith(`${workspace}/`))
    );
  }

  function backSteps() {
    // Skip repeated entries for the current page after form submissions.
    const navigation = window.navigation;
    if (navigation?.currentEntry) {
      const entries = navigation.entries();
      const index = navigation.currentEntry.index;
      for (let previous = index - 1; previous >= 0; previous--) {
        if (!entries[previous].url) return 0;
        const url = new URL(entries[previous].url);
        if (url.pathname !== location.pathname) {
          return isWorkspacePage(url) ? index - previous : 0;
        }
      }
      return 0;
    }

    // On browsers without the Navigation API, use normal browser history
    // when the page was opened from another page in the same workspace.
    if (document.referrer && history.length > 1) {
      const referrer = new URL(document.referrer);
      if (isWorkspacePage(referrer) && referrer.pathname !== location.pathname) {
        return 1;
      }
    }
    return 0;
  }

  links.forEach((link) => {
    link.addEventListener("click", (event) => {
      if (
        event.button !== 0 || event.ctrlKey || event.metaKey ||
        event.shiftKey || event.altKey
      ) return;
      const steps = backSteps();
      if (steps) {
        event.preventDefault();
        history.go(-steps);
      }
    });
  });
})();
