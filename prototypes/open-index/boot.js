(() => {
  const allowed = ["vermilion", "cobalt", "moss", "iris", "night"];
  try {
    const value = localStorage.getItem("atlas-open-index-theme");
    if (allowed.includes(value)) document.documentElement.dataset.theme = value;
  } catch {}
})();
