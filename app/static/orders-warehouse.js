(() => {
  const section = document.querySelector("#orders");
  if (!section) return;
  const rows = [...section.querySelectorAll("[data-order]")];
  const search = section.querySelector(".order-search");
  const input = search.querySelector("[name=order_q]");
  const statusInput = search.querySelector("[name=order_status]");
  const filters = [...section.querySelectorAll(".order-filters a")];
  const clear = search.querySelector(".search-clear");
  const empty = section.querySelector(".orders-empty");
  const more = section.querySelector(".orders-more");
  const summary = section.querySelector(".orders-summary");
  const pageSize = Number(section.dataset.pageSize);
  let limit = Math.max(pageSize, rows.filter((row) => !row.hidden).length);
  const modeToggle = section.querySelector(".orders-mode-toggle");
  const params = new URLSearchParams(window.location.search);
  const saved = history.state?.warehouseOrders;
  if (saved) {
    input.value = saved.query;
    statusInput.value = saved.status;
    limit = saved.limit;
    filters.forEach((link) => {
      if (link.dataset.status === saved.status) {
        link.setAttribute("aria-current", "page");
      } else {
        link.removeAttribute("aria-current");
      }
    });
  }
  const processingControls = [
    ...section.querySelectorAll("[data-processing-control]"),
  ];
  const deliveryButtons = section.querySelectorAll(".prepare-delivery");
  const dateInputs = [
    ...section.querySelectorAll(".arrival-form [name=exp_doa]"),
  ];
  function setProcessingMode(enabled) {
    processingControls.forEach((control) => {
      control.hidden = !enabled;
    });
    dateInputs.forEach((dateInput) => {
      dateInput.readOnly = !enabled;
    });
    modeToggle.setAttribute("aria-pressed", String(enabled));
    modeToggle.textContent = enabled ? "Back to viewing" : "Start processing";
  }
  modeToggle.hidden = false;
  setProcessingMode(
    saved?.processingMode ??
      (params.get("processing_mode") === "1" || params.has("open_order")),
  );
  modeToggle.addEventListener("click", () =>
    setProcessingMode(modeToggle.getAttribute("aria-pressed") !== "true"),
  );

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
    const processingTab = [
      "processing",
      "partially_delivered"
    ].includes(statusInput.value);
    deliveryButtons.forEach((button) => {
      button.disabled = !processingTab || button.dataset.hasReservation !== "true";
    });
    let count = 0;
    for (const row of rows) {
      const fields = [
        row.dataset.id,
        `ord-${row.dataset.id}`,
        row.dataset.pharmacy,
        row.dataset.submittedBy,
        row.dataset.date,
        row.dataset.state.replaceAll("_", " "),
        ...row.dataset.medicines.split("|"),
      ].map((field) => field.toLowerCase());
      const match =
        (statusInput.value === "all" ||
          row.dataset.state === statusInput.value) &&
        terms.every((term) => fields.some((field) => matches(field, term)));
      row.hidden = !match || count >= limit;
      const toggle = row.querySelector(".order-details-toggle");
      document.getElementById(toggle.getAttribute("aria-controls")).hidden =
        row.hidden || toggle.getAttribute("aria-expanded") !== "true";
      if (match) count++;
    }
    section.querySelector(".count").textContent = count;
    const shown = Math.min(count, limit);
    summary.textContent = `Showing ${shown} of ${count} · ${count - shown} remaining`;
    more.hidden = shown === count;
    empty.hidden = count > 0;
    clear.hidden = !input.value;
    section
      .querySelectorAll(".arrival-form [name=order_q]")
      .forEach((field) => {
        field.value = input.value;
      });
    section
      .querySelectorAll(".arrival-form [name=order_status]")
      .forEach((field) => {
        field.value = statusInput.value;
      });
  }
  rows.forEach((row) => {
    const toggle = row.querySelector(".order-details-toggle");
    toggle.hidden = false;
    const expanded = saved
      ? saved.expanded.includes(row.dataset.id)
      : params.get("open_order") === row.dataset.id;
    if (expanded) {
      toggle.setAttribute("aria-expanded", "true");
      toggle.textContent = "Hide";
    }
    toggle.addEventListener("click", () => {
      const expanded = toggle.getAttribute("aria-expanded") !== "true";
      toggle.setAttribute("aria-expanded", String(expanded));
      toggle.textContent = expanded ? "Hide" : "View";
      document.getElementById(toggle.getAttribute("aria-controls")).hidden =
        !expanded;
    });
  });
  window.addEventListener("pagehide", () => {
    const expanded = rows.filter((row) => {
      const toggle = row.querySelector(".order-details-toggle");
      return toggle.getAttribute("aria-expanded") === "true";
    }).map((row) => row.dataset.id);
    history.replaceState({
      ...history.state,
      warehouseOrders: {
        query: input.value,
        status: statusInput.value,
        limit,
        processingMode: modeToggle.getAttribute("aria-pressed") === "true",
        expanded,
      },
    }, "");
  });
  search.addEventListener("submit", (event) => event.preventDefault());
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
  filters.forEach((link) =>
    link.addEventListener("click", (event) => {
      event.preventDefault();
      statusInput.value = link.dataset.status;
      limit = pageSize;
      filters.forEach((filterLink) =>
        filterLink.removeAttribute("aria-current"),
      );
      link.setAttribute("aria-current", "page");
      filter();
    }),
  );
  more.addEventListener("submit", (event) => {
    event.preventDefault();
    limit += pageSize;
    filter();
  });
  section.querySelectorAll(".use-suggestion").forEach((button) => {
    button.hidden = false;
    button.addEventListener("click", () => {
      document.getElementById(button.dataset.target).value =
        button.dataset.quantity;
    });
  });
  section.querySelectorAll(".arrival-form").forEach((form) => {
    const dateInput = form.querySelector("[name=exp_doa]");
    const message = form.querySelector(".arrival-message");
    let savedDate = dateInput.value;
    form.addEventListener("submit", (event) => event.preventDefault());
    dateInput.addEventListener("change", async () => {
      if (!dateInput.validity.valid || dateInput.value === savedDate) return;
      const data = new FormData(form);
      dateInput.disabled = true;
      message.textContent = "Saving…";
      try {
        const response = await fetch(form.action, {
          method: "POST",
          body: data,
          headers: { "X-Requested-With": "XMLHttpRequest" },
        });
        if (
          !response.ok ||
          response.redirected ||
          !response.headers.get("content-type")?.includes("application/json")
        ) {
          throw new Error("Could not save. Please sign in again or retry.");
        }
        savedDate = (await response.json()).exp_doa;
        message.textContent = "Saved";
      } catch (error) {
        dateInput.value = savedDate;
        message.textContent = error.message;
      } finally {
        dateInput.disabled = false;
      }
    });
  });
  filter();
})();
