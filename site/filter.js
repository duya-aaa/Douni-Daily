const navigation = document.querySelector("nav");
const sections = document.querySelectorAll("[data-category]");
const dailyGrid = document.querySelector(".daily-grid");

navigation.hidden = false;

navigation.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-filter]");
  if (!button) return;
  const category = button.dataset.filter;
  for (const option of navigation.querySelectorAll("button")) {
    option.setAttribute("aria-pressed", String(option === button));
  }
  for (const section of sections) {
    section.hidden = category !== "all" && section.dataset.category !== category;
  }
  if (dailyGrid) {
    const visible = dailyGrid.querySelectorAll(":scope > section:not([hidden])").length;
    dailyGrid.hidden = visible === 0;
  }
});
