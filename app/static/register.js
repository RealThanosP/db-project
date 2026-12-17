(() => {
  const choices = document.querySelectorAll('input[name="pharmacy_mode"]');
  const fields = document.querySelectorAll("[data-pharmacy-mode]");

  function updateFields() {
    const selected = document.querySelector(
      'input[name="pharmacy_mode"]:checked',
    );
    for (const field of fields) {
      field.disabled =
        !selected || field.dataset.pharmacyMode !== selected.value;
    }
  }

  for (const choice of choices) choice.addEventListener("change", updateFields);
  updateFields();
})();
