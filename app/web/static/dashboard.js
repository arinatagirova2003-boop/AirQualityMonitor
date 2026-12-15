(function () {
  var reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
  var css = AirCharts.css;

  /* ---------- AQI number count-up (runs together with the gauge sweep) ---------- */
  var number = document.querySelector('.gauge__number[data-count]');
  if (number && !reduceMotion) {
    var target = parseInt(number.dataset.count, 10) || 0;
    var start = performance.now();
    var duration = 1400;
    number.textContent = '0';
    (function tick(now) {
      var t = Math.min((now - start) / duration, 1);
      var eased = 1 - Math.pow(1 - t, 3);
      number.textContent = Math.round(target * eased);
      if (t < 1) requestAnimationFrame(tick);
    })(start);
  }

  /* ---------- Dust: particle count follows the measured PM2.5 ---------- */
  var hero = document.querySelector('.hero');
  var canvas = document.getElementById('dust');
  if (hero && canvas) {
    var ctx = canvas.getContext('2d');
    var pm = parseFloat(hero.dataset.pm) || 0;
    var particles = [];
    var width = 0, height = 0, ratio = Math.min(window.devicePixelRatio || 1, 2);

    function resize() {
      width = hero.clientWidth;
      height = hero.clientHeight;
      canvas.width = width * ratio;
      canvas.height = height * ratio;
      canvas.style.width = width + 'px';
      canvas.style.height = height + 'px';
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      // ~6 particles per µg/m³ on a 1280px-wide hero, scaled by area.
      var count = Math.round(Math.min(Math.max(pm * 6, 25), 520) * (width * height) / (1280 * 560));
      particles = [];
      for (var i = 0; i < count; i++) particles.push(spawn(true));
    }

    function spawn(anywhere) {
      return {
        x: Math.random() * width,
        y: anywhere ? Math.random() * height : height + 10,
        r: Math.random() * 1.8 + 0.4,
        speed: Math.random() * 0.25 + 0.05,
        drift: Math.random() * 0.4 + 0.15,
        phase: Math.random() * Math.PI * 2,
        alpha: Math.random() * 0.5 + 0.2
      };
    }

    function draw(time) {
      ctx.clearRect(0, 0, width, height);
      var color = css('--dust');
      for (var i = 0; i < particles.length; i++) {
        var p = particles[i];
        if (!reduceMotion) {
          // Slow wind to the right with a gentle vertical sway.
          p.x += p.drift;
          p.y -= p.speed * 0.4 - Math.sin(time / 2400 + p.phase) * 0.12;
          if (p.x > width + 5) { p.x = -5; }
          if (p.y < -5 || p.y > height + 5) { particles[i] = spawn(false); p = particles[i]; p.y = Math.random() * height; p.x = -5; }
        }
        ctx.globalAlpha = p.alpha;
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      if (!reduceMotion && !document.hidden) requestAnimationFrame(draw);
    }

    resize();
    window.addEventListener('resize', resize);
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden && !reduceMotion) requestAnimationFrame(draw);
    });
    requestAnimationFrame(draw);
  }

  /* ---------- 24h PM2.5 chart ---------- */
  var dayData = JSON.parse(document.getElementById('day-data').textContent);
  var dayCanvas = document.getElementById('day-chart');
  if (dayCanvas && dayData.labels.length) {
    AirCharts.themedChart(dayCanvas, function () {
      var line = css('--accent');
      var options = AirCharts.baseOptions();
      options.plugins.thresholds = {
        lines: [
          { value: dayData.warning, label: 'попередження', color: css('--moderate') },
          { value: dayData.critical, label: 'критичний поріг', color: css('--bad') }
        ]
      };
      var max = Math.max.apply(null, dayData.pm2_5.filter(function (v) { return v != null; }).concat([0]));
      options.scales.y.suggestedMax = Math.max(max * 1.15, (dayData.warning || 0) * 1.2);
      options.scales.y.title = { display: true, text: 'мкг/м³', color: css('--ink-2'), font: { family: 'Manrope', size: 11 } };
      options.plugins.tooltip.callbacks = {
        label: function (item) { return ' PM2.5: ' + item.formattedValue + ' мкг/м³'; },
        afterLabel: function (item) {
          var a = dayData.aqi[item.dataIndex];
          return a == null ? '' : ' AQI: ' + a;
        }
      };
      return {
        type: 'line',
        data: {
          labels: dayData.labels,
          datasets: [{
            label: 'PM2.5',
            data: dayData.pm2_5,
            borderColor: line,
            borderWidth: 2,
            tension: 0.35,
            pointRadius: 0,
            pointHoverRadius: 5,
            pointHoverBackgroundColor: line,
            pointHoverBorderColor: css('--surface'),
            pointHoverBorderWidth: 2,
            fill: true,
            backgroundColor: function (context) {
              var area = context.chart.chartArea;
              if (!area) return 'transparent';
              var g = context.chart.ctx.createLinearGradient(0, area.top, 0, area.bottom);
              g.addColorStop(0, css('--accent-fill'));
              g.addColorStop(1, 'transparent');
              return g;
            }
          }]
        },
        options: options,
        plugins: [AirCharts.thresholdPlugin]
      };
    });
  }

  /* ---------- Map of stations ---------- */
  var mapEl = document.getElementById('map');
  var points = JSON.parse(document.getElementById('map-data').textContent);
  if (mapEl && window.L && points.length) {
    var map = L.map(mapEl, { scrollWheelZoom: false, zoomControl: true, attributionControl: true });
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 12,
      attribution: '&copy; OpenStreetMap'
    }).addTo(map);

    var bounds = [];
    points.forEach(function (p) {
      var icon = L.divIcon({
        className: 'station-pin station-pin--' + p.level + (p.current ? ' is-current' : ''),
        html: '<span class="station-pin__ring"></span><span class="station-pin__dot">' + (p.aqi == null ? '' : p.aqi) + '</span>',
        iconSize: [34, 34],
        iconAnchor: [17, 17]
      });
      var popup = document.createElement('div');
      popup.className = 'map-popup';
      var title = document.createElement('strong');
      title.textContent = p.name;
      var info = document.createElement('span');
      info.textContent = p.aqi == null ? 'Немає даних' : 'AQI ' + p.aqi + ', ' + p.label + (p.pm2_5 != null ? '. PM2.5: ' + p.pm2_5.toFixed(1) : '');
      var link = document.createElement('a');
      link.href = '/?station_id=' + p.id;
      link.textContent = 'Відкрити місто';
      popup.append(title, info, link);

      L.marker([p.lat, p.lon], { icon: icon, title: p.name, keyboard: true })
        .bindPopup(popup)
        .addTo(map);
      bounds.push([p.lat, p.lon]);
    });
    map.fitBounds(bounds, { padding: [40, 40], maxZoom: 7 });
  }
})();
