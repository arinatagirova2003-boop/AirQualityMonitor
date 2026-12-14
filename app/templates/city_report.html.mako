<!DOCTYPE html>
<html lang="uk">
<head>
  <meta charset="UTF-8">
  <style>
   @font-face {font-family: "DejaVu Sans";src: url("${font_path}") format("truetype");}
    body { font-family: DejaVu Sans, Arial, sans-serif; font-size: 11px; color: #222; }
    h1 { font-size: 18px; margin-bottom: 4px; }
    h2 { font-size: 14px; margin-top: 18px; border-bottom: 1px solid #ccc; padding-bottom: 4px; }
    .meta { color: #555; margin-bottom: 12px; }
    table { width: 100%; border-collapse: collapse; margin-top: 8px; }
    th, td { border: 1px solid #ccc; padding: 5px 6px; text-align: left; }
    th { background-color: #f0f3f7; font-weight: bold; }
  </style>
</head>
<body>
  <h1>Екологічний звіт стану якості повітря</h1>
  <div class="meta">
    <strong>Станція / місто:</strong> ${station.name} (ID: ${station.id}, ${station.latitude}, ${station.longitude})<br>
    <strong>Період звіту:</strong> ${date_from} — ${date_to}<br>
    <strong>Сформовано:</strong> ${generated_at}
  </div>

  <h2>1. Щодобові агреговані показники</h2>
  % if summaries:
  <table>
    <thead>
      <tr>
        <th>Дата</th>
        <th>Сер. PM2.5</th>
        <th>Макс. PM2.5</th>
        <th>Сер. PM10</th>
        <th>Макс. PM10</th>
        <th>Найгірший AQI</th>
        <th>Рівень небезпеки</th>
      </tr>
    </thead>
    <tbody>
      % for row in summaries:
      <tr>
        <td>${row.summary_date}</td>
        <td>${row.avg_pm2_5}</td>
        <td>${row.max_pm2_5}</td>
        <td>${row.avg_pm10}</td>
        <td>${row.max_pm10}</td>
        <td>${row.worst_aqi}</td>
        <td>${row.hazard_level}</td>
      </tr>
      % endfor
    </tbody>
  </table>
  % else:
  <p>За обраний період щодобові агреговані дані відсутні.</p>
  % endif

  <h2>2. Зафіксовані інциденти та перевищення ГДК</h2>
  % if incidents:
  <table>
    <thead>
      <tr>
        <th>Забруднювач</th>
        <th>Значення</th>
        <th>Поріг</th>
        <th>Виявлено</th>
        <th>Завершено</th>
      </tr>
    </thead>
    <tbody>
      % for inc in incidents:
      <tr>
        <td>${inc.pollutant}</td>
        <td>${inc.measured_value}</td>
        <td>${inc.threshold_value}</td>
        <td>${inc.detected_at}</td>
        <td>${inc.resolved_at or "Активний"}</td>
      </tr>
      % endfor
    </tbody>
  </table>
  % else:
  <p>Перевищень порогових нормативів за обраний період не зафіксовано.</p>
  % endif
</body>
</html>