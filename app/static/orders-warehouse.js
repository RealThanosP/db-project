(() => {
  const section = document.querySelector('#orders');
  if (!section) return;
  const rows = [...section.querySelectorAll('[data-order]')];
  const search = section.querySelector('.order-search');
  const input = search.querySelector('[name=order_q]');
  const statusInput = search.querySelector('[name=order_status]');
  const filters = [...section.querySelectorAll('.order-filters a')];
  const clear = search.querySelector('.search-clear');
  const empty = section.querySelector('.orders-empty');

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
    let count = 0;
    for (const row of rows) {
      const fields = [row.dataset.id, `ord-${row.dataset.id}`, row.dataset.pharmacy,
        row.dataset.submittedBy, row.dataset.date, row.dataset.state.replaceAll('_', ' '),
        ...row.dataset.medicines.split('|')].map((field) => field.toLowerCase());
      const match = (statusInput.value === 'all' || row.dataset.state === statusInput.value)
        && terms.every((term) => fields.some((field) => matches(field, term)));
      row.hidden = !match;
      const toggle = row.querySelector('.order-details-toggle');
      document.getElementById(toggle.getAttribute('aria-controls')).hidden = !match || toggle.getAttribute('aria-expanded') !== 'true';
      if (match) count++;
    }
    section.querySelector('.count').textContent = count;
    empty.hidden = count > 0;
    clear.hidden = !input.value;
    section.querySelectorAll('.arrival-form [name=order_q]').forEach((field) => { field.value = input.value; });
    section.querySelectorAll('.arrival-form [name=order_status]').forEach((field) => { field.value = statusInput.value; });
  }
  rows.forEach((row) => {
    const toggle = row.querySelector('.order-details-toggle');
    toggle.hidden = false;
    toggle.addEventListener('click', () => {
      const expanded = toggle.getAttribute('aria-expanded') !== 'true';
      toggle.setAttribute('aria-expanded', String(expanded));
      toggle.textContent = expanded ? 'Hide' : 'View';
      document.getElementById(toggle.getAttribute('aria-controls')).hidden = !expanded;
    });
  });
  search.addEventListener('submit', (event) => event.preventDefault());
  input.addEventListener('input', filter);
  clear.addEventListener('click', () => { input.value = ''; filter(); input.focus(); });
  filters.forEach((link) => link.addEventListener('click', (event) => {
    event.preventDefault();
    statusInput.value = link.dataset.status;
    filters.forEach((filterLink) => filterLink.removeAttribute('aria-current'));
    link.setAttribute('aria-current', 'page');
    filter();
  }));
  section.querySelectorAll('.arrival-form').forEach((form) => {
    const dateInput = form.querySelector('[name=exp_doa]');
    const message = form.querySelector('.arrival-message');
    let savedDate = dateInput.value;
    form.addEventListener('submit', (event) => event.preventDefault());
    dateInput.addEventListener('change', async () => {
      if (!dateInput.validity.valid || dateInput.value === savedDate) return;
      const data = new FormData(form);
      dateInput.disabled = true;
      message.textContent = 'Saving…';
      try {
        const response = await fetch(form.action, {method: 'POST', body: data, headers: {'X-Requested-With': 'XMLHttpRequest'}});
        if (!response.ok || response.redirected || !response.headers.get('content-type')?.includes('application/json')) {
          throw new Error('Could not save. Please sign in again or retry.');
        }
        savedDate = (await response.json()).exp_doa;
        message.textContent = 'Saved';
      } catch (error) {
        dateInput.value = savedDate;
        message.textContent = error.message;
      } finally { dateInput.disabled = false; }
    });
  });
  filter();
})();
