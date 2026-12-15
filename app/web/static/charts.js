/* Shared Chart.js setup: colours come from CSS variables so both themes work. */
(function () {
  function css(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  // Horizontal dashed threshold lines with a text label at the right edge.
  var thresholdPlugin = {
    id: 'thresholds',
    afterDatasetsDraw: function (chart, args, opts) {
      var lines = (opts && opts.lines) || [];
      var area = chart.chartArea;
      var y = chart.scales.y;
      var ctx = chart.ctx;
      lines.forEach(function (line) {
        if (line.value == null || line.value > y.max || line.value < y.min) return;
        var py = y.getPixelForValue(line.value);
        ctx.save();
        ctx.strokeStyle = line.color;
        ctx.lineWidth = 1.5;
        ctx.setLineDash([5, 5]);
        ctx.beginPath();
        ctx.moveTo(area.left, py);
        ctx.lineTo(area.right, py);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.font = '600 11px Manrope, sans-serif';
        ctx.fillStyle = css('--ink-2');
        ctx.textAlign = 'right';
        ctx.fillText(line.label + ' ' + line.value, area.right - 4, py - 6);
        ctx.restore();
      });
    }
  };

  function baseOptions(extra) {
    var ink2 = css('--ink-2');
    var grid = css('--grid');
    var opts = {
      responsive: true,
      maintainAspectRatio: false,
      animation: matchMedia('(prefers-reduced-motion: reduce)').matches ? false : { duration: 900, easing: 'easeOutQuart' },
      interaction: { mode: 'index', intersect: false },
      layout: { padding: { top: 8, right: 4 } },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: css('--surface'),
          titleColor: css('--ink'),
          bodyColor: css('--ink'),
          borderColor: css('--line'),
          borderWidth: 1,
          padding: 10,
          boxPadding: 4,
          usePointStyle: true,
          titleFont: { family: 'Manrope', weight: '700' },
          bodyFont: { family: 'Manrope' }
        }
      },
      scales: {
        x: {
          grid: { display: false },
          border: { color: grid },
          ticks: { color: ink2, font: { family: 'Manrope', size: 11 }, maxRotation: 0, autoSkipPadding: 14 }
        },
        y: {
          beginAtZero: true,
          grid: { color: grid },
          border: { display: false },
          ticks: { color: ink2, font: { family: 'Manrope', size: 11 }, padding: 6 }
        }
      }
    };
    return Object.assign(opts, extra || {});
  }

  // Build a chart now and rebuild it whenever the theme changes.
  function themedChart(canvas, build) {
    var chart = new Chart(canvas, build());
    document.addEventListener('themechange', function () {
      chart.destroy();
      chart = new Chart(canvas, build());
    });
    return chart;
  }

  window.AirCharts = { css: css, thresholdPlugin: thresholdPlugin, baseOptions: baseOptions, themedChart: themedChart };
})();
