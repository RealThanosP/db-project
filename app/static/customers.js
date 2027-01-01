(() => {
  const catalog = document.querySelector("#customers");
  if (!catalog) return;
  const form = catalog.querySelector(".search");
  const input = form.querySelector("input[type=search]");
  const clear = form.querySelector(".search-clear");
  const rows = [...catalog.querySelectorAll("[data-customer-name]")];
  const empty = catalog.querySelector(".customers-empty");
  const count = catalog.querySelector(".count");
  const summary = catalog.querySelector(".catalog-summary");
  const more = catalog.querySelector(".catalog-more");
  const pageSize = Number(catalog.dataset.pageSize);
  let limit = Math.max(pageSize, rows.filter((row) => !row.hidden).length);
  const saved = history.state?.customers;
  if (saved) {
    input.value = saved.query;
    limit = saved.limit;
  }

  window.addEventListener("pagehide", () => {
    history.replaceState({
      ...history.state,
      customers: { query: input.value, limit },
    }, "");
  });

  function matches(text, term) {
    let position = 0;
    for (const character of text) {
      if (character === term[position]) position++;
      if (position === term.length) return true;
    }
    return false;
  }

  function filter() {
    const terms = input.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    let total = 0;
    for (const row of rows) {
      const fields = [
        row.dataset.customerName,
        row.dataset.customerCity,
        row.dataset.customerEmail,
        row.dataset.customerVat,
        ...row.dataset.customerPhones.split(", "),
      ].map((field) => field.toLowerCase());
      const match = terms.every((term) =>
        fields.some((field) => matches(field, term)),
      );
      row.hidden = !match || total >= limit;
      if (match) total++;
    }
    const shown = Math.min(total, limit);
    count.textContent = total;
    summary.textContent = `Showing ${shown} of ${total} · ${total - shown} remaining`;
    empty.hidden = total > 0;
    empty.firstElementChild.textContent = terms.length
      ? "No pharmacies match your search."
      : "No pharmacies yet.";
    more.hidden = shown === total;
    clear.hidden = !input.value;
  }

  form.addEventListener("submit", (event) => event.preventDefault());
  input.addEventListener("input", () => {
    limit = pageSize;
    filter();
  });
  clear.addEventListener("click", () => {
    input.value = "";
    limit = pageSize;
    filter();
    input.focus();
  });
  more.addEventListener("submit", (event) => {
    event.preventDefault();
    limit += pageSize;
    filter();
  });
  filter();
})();
