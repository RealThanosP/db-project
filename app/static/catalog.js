(() => {
  const catalog = document.querySelector("#catalog");
  if (!catalog) return;

  const form = catalog.querySelector(".search");
  const stockFilter = catalog.querySelector("#stock-filter");
  const input = form.querySelector("input");
  const clear = form.querySelector(".search-clear");
  const body = catalog.querySelector("tbody");
  const count = catalog.querySelector(".count");
  const summary = catalog.querySelector(".catalog-summary");
  const more = catalog.querySelector(".catalog-more");
  const pageSize = Number(catalog.dataset.pageSize);
  let limit = Math.max(
    pageSize,
    body.querySelectorAll("[data-medicine-name]:not([hidden])").length,
  );
  const empty = body.querySelector(".search-empty");
  const error = catalog.querySelector(".search-error");
  const saved = history.state?.catalog;
  if (saved) {
    input.value = saved.query;
    limit = saved.limit;
    if (stockFilter) stockFilter.value = saved.stock;
  }

  window.addEventListener("pagehide", () => {
    history.replaceState({
      ...history.state,
      catalog: {
        query: input.value,
        limit,
        stock: stockFilter?.value,
        scrollY: window.scrollY,
      },
    }, "");
  });

  // A subsequence match allows omitted letters as well as ordinary substrings.
  function matches(text, term) {
    let position = 0;
    for (const character of text) {
      if (character === term[position]) position++;
      if (position === term.length) return true;
    }
    return false;
  }

  function filter() {
    const terms = input.value
      .toLocaleLowerCase()
      .trim()
      .split(/\s+/)
      .filter(Boolean);
    const rows = [...body.querySelectorAll("[data-medicine-name]")];
    let total = 0;
    for (const row of rows) {
      const name = row.dataset.medicineName.toLocaleLowerCase();
      const barcode = row.dataset.barcode.toLocaleLowerCase();
      const substances = (
        row.dataset.activeSubstances || ""
      ).toLocaleLowerCase();

      const query = input.value.toLocaleLowerCase().trim();

      const match = terms.every(
        (term) => matches(name, term) || matches(barcode, term)
      ) || (query.length > 0 && substances.includes(query));
      

    const stockMatch =
      !stockFilter ||
      stockFilter.value === "all" ||
      row.dataset.stockStatus === stockFilter.value;

const visibleMatch = match && stockMatch;

row.hidden = !visibleMatch || total >= limit;

if (visibleMatch) total++;
    }
    const catalogEmpty = body.querySelector(".catalog-empty");
    if (catalogEmpty) catalogEmpty.hidden = terms.length > 0 || rows.length > 0;
    empty.hidden = total > 0 || (
      terms.length === 0 &&
      (!stockFilter || stockFilter.value === "all")
    );
    const shown = Math.min(total, limit);
    count.textContent = total;
    summary.textContent = `Showing ${shown} of ${total} · ${total - shown} remaining`;
    more.hidden = shown === total;
    clear.hidden = !input.value;
  }

  form.addEventListener("submit", (event) => event.preventDefault());
  function resetSearch() {
    limit = pageSize;
    filter();
  }
  input.addEventListener("input", resetSearch);
  if (stockFilter) {
    stockFilter.addEventListener("change", resetSearch);
  }
  clear.addEventListener("click", () => {
    input.value = "";
    resetSearch();
    input.focus();
  });
  more.addEventListener("submit", (event) => {
    event.preventDefault();
    limit += pageSize;
    filter();
  });

  // A server-rendered ?q= page contains only matches; load all rows once so
  // editing or clearing that initial search can find the entire catalog.
  if (new URLSearchParams(window.location.search).has("q")) {
    input.disabled = true;
    fetch(window.location.pathname)
      .then((response) => {
        if (!response.ok) throw new Error("Catalog request failed");
        return response.text();
      })
      .then((html) => {
        const documentCopy = new DOMParser().parseFromString(html, "text/html");
        const fullBody = documentCopy.querySelector("#catalog tbody");
        if (!fullBody) throw new Error("Catalog missing from response");
        body.replaceChildren(
          ...fullBody.querySelectorAll("[data-medicine-name], .catalog-empty"),
          empty,
        );
        input.disabled = false;
        filter();
        if (saved) window.scrollTo(0, saved.scrollY);
      })
      .catch(() => {
        error.hidden = false;
      });
  } else {
    filter();
  }
})();
