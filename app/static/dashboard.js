// Dibuja los graficos a partir de <script type="application/json" data-chart>.
// Los datos nunca se interpretan como HTML ni como codigo.
(function () {
  const colors = {
    pandas: "#7fa2d6",
    polars_eager: "#d9b44a",
    polars_lazy: "#c08552",
    polars_streaming: "#8cc7a1",
    bronze: "#c08552",
    silver: "#aeb8c4",
    gold: "#d9b44a",
  };
  const fallback = ["#aeb8c4", "#7fa2d6", "#d9b44a", "#8cc7a1", "#c08552", "#e07a6f"];

  function draw(root) {
    if (!window.Chart) return;
    Chart.defaults.color = "#8a96a6";
    Chart.defaults.borderColor = "#2a3340";
    Chart.defaults.font.family = '"IBM Plex Sans", system-ui, sans-serif';
    Chart.defaults.locale = "es-ES";
    root.querySelectorAll("script[data-chart]").forEach(function (node) {
      const spec = JSON.parse(node.textContent);
      const canvas = document.getElementById(node.dataset.chart);
      if (!canvas) return;
      if (canvas._chart) canvas._chart.destroy();
      spec.data.datasets.forEach(function (set, index) {
        const color = colors[set.key] || fallback[index % fallback.length];
        set.backgroundColor = set.backgroundColor || color;
        set.borderColor = set.borderColor || color;
        set.maxBarThickness = set.maxBarThickness || 28;
      });
      spec.options = Object.assign({ responsive: true, maintainAspectRatio: false, animation: false }, spec.options || {});
      canvas._chart = new Chart(canvas, spec);
    });
  }

  document.addEventListener("DOMContentLoaded", function () { draw(document); });
  // Sin manejadores en linea: la politica CSP los bloquea.
  document.addEventListener("change", function (event) {
    if (event.target.matches("select[data-autosubmit]")) event.target.form.submit();
  });
  document.addEventListener("htmx:afterSettle", function (event) { draw(event.target); });
})();
