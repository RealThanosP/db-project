const compositionRows = document.getElementById("composition-rows");
const addButton = document.getElementById("add-composition-row");

if (compositionRows && addButton) {

    addButton.addEventListener("click", () => {

        if (compositionRows.children.length >= 30) return;

        const newRow = compositionRows.firstElementChild.cloneNode(true);

        newRow.querySelectorAll("input").forEach(input => {
            input.value = "";
        });

        newRow.querySelector(".remove-composition").hidden = false;

        compositionRows.appendChild(newRow);

        newRow.querySelector("input").focus();

        addButton.disabled = compositionRows.children.length >= 30;
    });

    compositionRows.addEventListener("click", event => {

        if (event.target.matches(".remove-composition")) {
            event.target.closest(".composition-row").remove();
            addButton.disabled = false;
        }

    });

}