document.querySelectorAll("#deliveries .delivery-details-toggle").forEach((button) => {
  const details = document.getElementById(button.getAttribute("aria-controls"));
  details.hidden = true;
  button.hidden = false;

  button.addEventListener("click", () => {
    const expanded = button.getAttribute("aria-expanded") !== "true";
    button.setAttribute("aria-expanded", String(expanded));
    button.textContent = expanded ? "Hide" : "View";
    details.hidden = !expanded;
  });
});
