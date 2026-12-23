"""
Serve a TradingView Lightweight Charts page for NIFTY 15-sec candle data.
Reads DEN_FILE and shows all indicators, signals, and peak analysis on hover.

Usage:  python chart.py
Opens:  http://localhost:8877
"""

import http.server
import json
import os
import webbrowser

import pandas as pd

import config

PORT = 8877
CSV_PATH = os.path.join(os.path.dirname(__file__), config.DEN_FILE)


def load_chart_data():
    """Read DEN_FILE CSV and return JSON-ready data for chart."""
    df = pd.read_csv(CSV_PATH)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df.sort_values("timestamp", inplace=True)
    # +19800 shifts UTC epoch to IST so chart X-axis shows correct local time
    df["time"] = df["timestamp"].apply(lambda x: int(x.timestamp()) + 19800)
    for col in ("signal", "cross_3MA_9EMA", "cross_3MA_18MA", "cross_9EMA_18MA", "cross_index"):
        if col in df.columns:
            df[col] = df[col].fillna("")

    candles = df[["time", "open", "high", "low", "close"]].dropna().to_dict("records")

    def series_data(col):
        subset = df[["time", col]].dropna()
        return [{"time": int(r["time"]), "value": round(r[col], 2)} for _, r in subset.iterrows()]

    ma3 = series_data("3MA") if "3MA" in df.columns else []
    ema9 = series_data("9EMA") if "9EMA" in df.columns else []
    ma18 = series_data("18MA") if "18MA" in df.columns else []

    # V / Inverted V markers + MA crossover markers
    CROSS_CFG = {
        "3MA↑9EMA":   ("belowBar", "#42a5f5", "arrowUp",   "3↑9"),
        "3MA↓9EMA":   ("aboveBar", "#42a5f5", "arrowDown",  "3↓9"),
        "3MA↑18MA":   ("belowBar", "#ab47bc", "arrowUp",   "3↑18"),
        "3MA↓18MA":   ("aboveBar", "#ab47bc", "arrowDown",  "3↓18"),
        "9EMA↑18MA":  ("belowBar", "#ffa726", "arrowUp",   "9↑18"),
        "9EMA↓18MA":  ("aboveBar", "#ffa726", "arrowDown",  "9↓18"),
    }
    markers = []
    for _, row in df.iterrows():
        if row.get("signal") == "V":
            markers.append({
                "time": int(row["time"]),
                "position": "belowBar",
                "color": "#00e676",
                "shape": "arrowUp",
                "text": "V",
            })
        elif row.get("signal") == "inverted V":
            markers.append({
                "time": int(row["time"]),
                "position": "aboveBar",
                "color": "#ff1744",
                "shape": "arrowDown",
                "text": "iV",
            })
        for col in ("cross_3MA_9EMA", "cross_3MA_18MA", "cross_9EMA_18MA"):
            val = row.get(col, "")
            if val and val in CROSS_CFG:
                pos, color, shape, text = CROSS_CFG[val]
                markers.append({
                    "time": int(row["time"]),
                    "position": pos,
                    "color": color,
                    "shape": shape,
                    "text": text,
                })
    markers.sort(key=lambda m: m["time"])

    # Tooltip lookup: time -> all indicator values
    tooltip_cols = [
        "3MA", "9EMA", "18MA",
        "angle_3MA", "angle_9EMA", "angle_18MA",
        "signal",
        "pct_3MA_to_9EMA", "pct_3MA_to_18MA",
        "norm_dist_3MA", "norm_dist_18MA", "norm_dist_diff",
        "pct_price_from_18MA",
        "cross_3MA_9EMA", "cross_3MA_18MA", "cross_9EMA_18MA",
        "angle_peak_to_cross", "cross_index",
    ]
    tooltips = {}
    for _, row in df.iterrows():
        t = int(row["time"])
        tip = {}
        for col in tooltip_cols:
            if col in df.columns:
                val = row[col]
                if pd.isna(val) or val == "":
                    continue
                tip[col] = round(val, 4) if isinstance(val, float) else val
        tooltips[str(t)] = tip

    pct18ma = series_data("pct_price_from_18MA") if "pct_price_from_18MA" in df.columns else []
    available_dates = sorted(df["timestamp"].dt.strftime("%Y-%m-%d").unique().tolist())
    return candles, ma3, ema9, ma18, markers, tooltips, available_dates, pct18ma


def build_html(candles, ma3, ema9, ma18, markers, tooltips, available_dates, pct18ma):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<title>NIFTY 15-sec Chart</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ background: #1a1a2e; font-family: 'Segoe UI', sans-serif; color: #e0e0e0;
          display: flex; flex-direction: column; height: 100vh; width: 100vw; overflow: hidden; }}
  #main-container {{ position: relative; flex: 7; min-height: 0; }}
  #sub-container  {{ position: relative; flex: 3; min-height: 0; border-top: 1px solid #2a2a4a; }}

  #tooltip {{
    position: absolute; top: 12px; left: 12px; z-index: 10;
    background: rgba(20, 20, 40, 0.92); border: 1px solid #444;
    border-radius: 6px; padding: 10px 14px;
    font-size: 12.5px; line-height: 1.55;
    pointer-events: none; min-width: 280px;
    backdrop-filter: blur(4px);
  }}
  #tooltip .title {{ font-weight: 700; font-size: 14px; margin-bottom: 4px; color: #fff; }}
  #tooltip .section {{ font-weight: 600; font-size: 11px; color: #666; text-transform: uppercase;
    letter-spacing: 0.5px; margin-top: 6px; margin-bottom: 2px; }}
  #tooltip .row {{ display: flex; justify-content: space-between; gap: 16px; }}
  #tooltip .label {{ color: #888; }}
  #tooltip .val {{ font-weight: 600; }}
  #tooltip hr {{ border: none; border-top: 1px solid #333; margin: 5px 0; }}
  .green {{ color: #26a69a; }}
  .red {{ color: #ef5350; }}
  .blue {{ color: #42a5f5; }}
  .orange {{ color: #ffa726; }}
  .purple {{ color: #ab47bc; }}
  .cyan {{ color: #00bcd4; }}
  .yellow {{ color: #ffeb3b; }}
  .signal-v {{ color: #00e676; font-weight: 700; }}
  .signal-iv {{ color: #ff1744; font-weight: 700; }}

  /* ── Calendar ── */
  #cal-wrapper {{
    position: absolute; top: 12px; right: 12px; z-index: 20;
    font-size: 13px;
  }}
  #cal-toggle {{
    background: rgba(20,20,40,0.92); border: 1px solid #444;
    border-radius: 6px; color: #e0e0e0; padding: 6px 14px;
    cursor: pointer; font-size: 13px; font-family: 'Segoe UI', sans-serif;
    backdrop-filter: blur(4px);
  }}
  #cal-toggle:hover {{ border-color: #42a5f5; color: #42a5f5; }}
  #cal-popup {{
    display: none; position: absolute; top: 36px; right: 0;
    background: rgba(15,15,30,0.98); border: 1px solid #444;
    border-radius: 8px; padding: 14px; width: 224px;
    backdrop-filter: blur(6px); box-shadow: 0 8px 32px rgba(0,0,0,0.6);
  }}
  #cal-popup.open {{ display: block; }}
  #cal-header {{
    display: flex; justify-content: space-between;
    align-items: center; margin-bottom: 10px;
  }}
  .cal-nav {{
    background: none; border: 1px solid #333; border-radius: 4px;
    color: #aaa; cursor: pointer; font-size: 15px; padding: 1px 8px;
    line-height: 1.4;
  }}
  .cal-nav:hover {{ border-color: #42a5f5; color: #42a5f5; }}
  #cal-month-label {{ font-weight: 700; color: #fff; font-size: 13px; }}
  #cal-grid {{
    display: grid; grid-template-columns: repeat(7, 1fr);
    gap: 2px; text-align: center;
  }}
  .cal-dh {{
    font-size: 10px; color: #555; padding: 3px 0; font-weight: 600;
  }}
  .cal-day {{
    font-size: 12px; padding: 5px 2px; border-radius: 4px;
    color: #444; line-height: 1;
  }}
  .cal-day.avail {{
    color: #ccc; cursor: pointer;
  }}
  .cal-day.avail:hover {{ background: #2a2a4a; color: #fff; }}
  .cal-day.sel {{
    background: #42a5f5 !important; color: #fff !important;
    font-weight: 700;
  }}
</style>
</head>
<body>
<div id="main-container">
  <div id="tooltip"></div>
  <div id="cal-wrapper">
    <button id="cal-toggle">&#128197; &nbsp;<span id="cal-label">—</span></button>
    <div id="cal-popup">
      <div id="cal-header">
        <button class="cal-nav" id="cal-prev">&#8249;</button>
        <span id="cal-month-label"></span>
        <button class="cal-nav" id="cal-next">&#8250;</button>
      </div>
      <div id="cal-grid"></div>
    </div>
  </div>
</div>
<div id="sub-container"></div>

<script src="https://unpkg.com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></script>
<script>
const allCandles  = {json.dumps(candles)};
const allMa3      = {json.dumps(ma3)};
const allEma9     = {json.dumps(ema9)};
const allMa18     = {json.dumps(ma18)};
const allMarkers  = {json.dumps(markers)};
const allPct18ma  = {json.dumps(pct18ma)};
const tooltips    = {json.dumps(tooltips)};
const availDates  = {json.dumps(available_dates)};

// epoch is already IST-shifted on the Python side (+19800)
function toDateIST(epoch) {{
  return new Date(epoch * 1000).toISOString().slice(0, 10);
}}

const CHART_OPTS = {{
  layout: {{ background: {{ color: '#1a1a2e' }}, textColor: '#d1d4dc' }},
  grid: {{
    vertLines: {{ color: 'rgba(42, 46, 57, 0.5)' }},
    horzLines: {{ color: 'rgba(42, 46, 57, 0.5)' }},
  }},
  crosshair: {{ mode: LightweightCharts.CrosshairMode.Normal }},
  timeScale: {{ timeVisible: true, secondsVisible: true, borderColor: '#333' }},
  rightPriceScale: {{ borderColor: '#333' }},
}};

// ── Main chart ────────────────────────────────────────────────────────────────
const mainEl = document.getElementById('main-container');
const chart = LightweightCharts.createChart(mainEl, {{
  ...CHART_OPTS,
  width: mainEl.clientWidth,
  height: mainEl.clientHeight,
  timeScale: {{ ...CHART_OPTS.timeScale, visible: false }},
}});

const candleSeries = chart.addCandlestickSeries({{
  upColor: '#26a69a', downColor: '#ef5350',
  borderUpColor: '#26a69a', borderDownColor: '#ef5350',
  wickUpColor: '#26a69a', wickDownColor: '#ef5350',
}});
const ma3Series  = chart.addLineSeries({{ color: '#42a5f5', lineWidth: 1, title: '3MA' }});
const ema9Series = chart.addLineSeries({{ color: '#ffa726', lineWidth: 1, title: '9EMA' }});
const ma18Series = chart.addLineSeries({{ color: '#ab47bc', lineWidth: 1, title: '18MA' }});

// ── Sub chart: % price from 18MA ──────────────────────────────────────────────
const subEl = document.getElementById('sub-container');
const subChart = LightweightCharts.createChart(subEl, {{
  ...CHART_OPTS,
  width: subEl.clientWidth,
  height: subEl.clientHeight,
}});

const pct18maSeries = subChart.addLineSeries({{
  color: '#00bcd4',
  lineWidth: 1,
  title: '% from 18MA',
  priceFormat: {{ type: 'custom', minMove: 0.0001, formatter: v => v.toFixed(4) + '%' }},
}});
const zeroSeries = subChart.addLineSeries({{
  color: 'rgba(255,255,255,0.25)',
  lineWidth: 1,
  lineStyle: 2,
  priceFormat: {{ type: 'price', precision: 0, minMove: 1 }},
  lastValueVisible: false,
  priceLineVisible: false,
}});

// ── Sync time scales (bidirectional) ─────────────────────────────────────────
let _syncing = false;
function syncTo(src, dst) {{
  src.timeScale().subscribeVisibleLogicalRangeChange(range => {{
    if (_syncing || !range) return;
    _syncing = true;
    dst.timeScale().setVisibleLogicalRange(range);
    _syncing = false;
  }});
}}
syncTo(chart, subChart);
syncTo(subChart, chart);

// ── Date filter ───────────────────────────────────────────────────────────────
let activeDate = availDates[0];

function applyDate(date) {{
  activeDate = date;
  candleSeries.setData(allCandles.filter(x => toDateIST(x.time) === date));
  ma3Series.setData(allMa3.filter(x => toDateIST(x.time) === date));
  ema9Series.setData(allEma9.filter(x => toDateIST(x.time) === date));
  ma18Series.setData(allMa18.filter(x => toDateIST(x.time) === date));
  candleSeries.setMarkers(allMarkers.filter(x => toDateIST(x.time) === date));
  const dayPct = allPct18ma.filter(x => toDateIST(x.time) === date);
  pct18maSeries.setData(dayPct);
  zeroSeries.setData(dayPct.map(x => ({{ time: x.time, value: 0 }})));
  chart.timeScale().fitContent();
  subChart.timeScale().fitContent();
  document.getElementById('cal-label').textContent = date;
  renderCalendar();
}}

// ── Calendar widget ───────────────────────────────────────────────────────────
const MONTHS = ['January','February','March','April','May','June',
                'July','August','September','October','November','December'];
const DAYS   = ['Su','Mo','Tu','We','Th','Fr','Sa'];

let calYear, calMonth;
(function() {{
  const d = new Date(availDates[0]);
  calYear  = d.getFullYear();
  calMonth = d.getMonth();
}})();

function renderCalendar() {{
  document.getElementById('cal-month-label').textContent =
    MONTHS[calMonth] + ' ' + calYear;

  const grid = document.getElementById('cal-grid');
  grid.innerHTML = '';

  DAYS.forEach(d => {{
    const el = document.createElement('div');
    el.className = 'cal-dh'; el.textContent = d; grid.appendChild(el);
  }});

  const firstDow = new Date(calYear, calMonth, 1).getDay();
  for (let i = 0; i < firstDow; i++) {{
    const el = document.createElement('div'); el.className = 'cal-day';
    grid.appendChild(el);
  }}

  const days = new Date(calYear, calMonth + 1, 0).getDate();
  for (let d = 1; d <= days; d++) {{
    const ds = calYear + '-' +
               String(calMonth + 1).padStart(2, '0') + '-' +
               String(d).padStart(2, '0');
    const el = document.createElement('div');
    el.textContent = d;
    el.className = 'cal-day' +
                   (availDates.includes(ds) ? ' avail' : '') +
                   (ds === activeDate ? ' sel' : '');
    if (availDates.includes(ds)) {{
      el.onclick = () => {{ applyDate(ds); closeCalendar(); }};
    }}
    grid.appendChild(el);
  }}
}}

function openCalendar()  {{ document.getElementById('cal-popup').classList.add('open'); }}
function closeCalendar() {{ document.getElementById('cal-popup').classList.remove('open'); }}
function toggleCalendar() {{
  document.getElementById('cal-popup').classList.toggle('open');
}}

document.getElementById('cal-toggle').addEventListener('click', e => {{
  e.stopPropagation(); toggleCalendar(); renderCalendar();
}});
document.getElementById('cal-prev').addEventListener('click', e => {{
  e.stopPropagation();
  calMonth--; if (calMonth < 0) {{ calMonth = 11; calYear--; }}
  renderCalendar();
}});
document.getElementById('cal-next').addEventListener('click', e => {{
  e.stopPropagation();
  calMonth++; if (calMonth > 11) {{ calMonth = 0; calYear++; }}
  renderCalendar();
}});
document.addEventListener('click', () => closeCalendar());

// Load first date on start
applyDate(availDates[0]);

// ── Tooltip on crosshair move ──
const tooltipEl = document.getElementById('tooltip');
// crosshair on sub-chart syncs via time scale; no separate tooltip needed

chart.subscribeCrosshairMove(param => {{
  if (!param || !param.time || !param.seriesData) {{
    tooltipEl.innerHTML = '';
    return;
  }}

  const ohlc = param.seriesData.get(candleSeries);
  if (!ohlc) {{ tooltipEl.innerHTML = ''; return; }}

  const tip = tooltips[String(param.time)] || {{}};
  const change = ohlc.close - ohlc.open;
  const changeClass = change >= 0 ? 'green' : 'red';

  const fmt = v => v !== undefined && v !== null ? Number(v).toFixed(2) : '—';
  const fmtPct = v => v !== undefined && v !== null ? Number(v).toFixed(4) + '%' : '—';
  const fmtDeg = v => v !== undefined && v !== null ? Number(v).toFixed(2) + '\u00B0' : '—';

  // Signal row
  let signalHtml = '';
  if (tip.signal === 'V') {{
    signalHtml = '<div class="row"><span class="label">Signal</span><span class="signal-v">\u25B2 V</span></div>';
  }} else if (tip.signal === 'inverted V') {{
    signalHtml = '<div class="row"><span class="label">Signal</span><span class="signal-iv">\u25BC Inverted V</span></div>';
  }}

  // Peak analysis (only shown on signal candles)
  let peakHtml = '';
  if (tip.signal) {{
    peakHtml = `
      <hr/>
      <div class="section">Peak Analysis</div>
      <div class="row"><span class="label">%3MA\u21929EMA</span><span class="val cyan">${{fmtPct(tip.pct_3MA_to_9EMA)}}</span></div>
      <div class="row"><span class="label">%3MA\u219218MA</span><span class="val cyan">${{fmtPct(tip.pct_3MA_to_18MA)}}</span></div>
      <div class="row"><span class="label">Angle\u2192Cross</span><span class="val yellow">${{fmtDeg(tip.angle_peak_to_cross)}}</span></div>
      <div class="row"><span class="label">Cross At</span><span class="val" style="font-size:11px">${{tip.cross_index || '\u2014'}}</span></div>
    `;
  }}

  tooltipEl.innerHTML = `
    <div class="title">NIFTY &nbsp; <span class="${{changeClass}}">${{change >= 0 ? '+' : ''}}${{change.toFixed(2)}}</span></div>
    <div class="row"><span class="label">O</span><span class="val">${{fmt(ohlc.open)}}</span></div>
    <div class="row"><span class="label">H</span><span class="val">${{fmt(ohlc.high)}}</span></div>
    <div class="row"><span class="label">L</span><span class="val">${{fmt(ohlc.low)}}</span></div>
    <div class="row"><span class="label">C</span><span class="val">${{fmt(ohlc.close)}}</span></div>
    <hr/>
    <div class="section">Moving Averages</div>
    <div class="row"><span class="label">3MA</span><span class="val blue">${{fmt(tip['3MA'])}}</span></div>
    <div class="row"><span class="label">9EMA</span><span class="val orange">${{fmt(tip['9EMA'])}}</span></div>
    <div class="row"><span class="label">18MA</span><span class="val purple">${{fmt(tip['18MA'])}}</span></div>
    <hr/>
    <div class="section">Angles</div>
    <div class="row"><span class="label">3MA</span><span class="val">${{fmtDeg(tip.angle_3MA)}}</span></div>
    <div class="row"><span class="label">9EMA</span><span class="val">${{fmtDeg(tip.angle_9EMA)}}</span></div>
    <div class="row"><span class="label">18MA</span><span class="val">${{fmtDeg(tip.angle_18MA)}}</span></div>
    ${{signalHtml}}
    <hr/>
    <div class="section">Price vs 18MA</div>
    <div class="row"><span class="label">% from 18MA</span><span class="val ${{tip.pct_price_from_18MA >= 0 ? 'green' : 'red'}}">${{tip.pct_price_from_18MA !== undefined ? (tip.pct_price_from_18MA >= 0 ? '+' : '') + Number(tip.pct_price_from_18MA).toFixed(4) + '%' : '—'}}</span></div>
    <hr/>
    <div class="section">Normalised Distance from 9EMA</div>
    <div class="row"><span class="label">3MA share</span><span class="val blue">${{tip.norm_dist_3MA !== undefined ? Number(tip.norm_dist_3MA).toFixed(4) : '—'}}</span></div>
    <div class="row"><span class="label">18MA share</span><span class="val purple">${{tip.norm_dist_18MA !== undefined ? Number(tip.norm_dist_18MA).toFixed(4) : '—'}}</span></div>
    <div class="row"><span class="label">Diff (3-18)</span><span class="val ${{tip.norm_dist_diff >= 0 ? 'green' : 'red'}}">${{tip.norm_dist_diff !== undefined ? (tip.norm_dist_diff >= 0 ? '+' : '') + Number(tip.norm_dist_diff).toFixed(4) : '—'}}</span></div>
    ${{(tip.cross_3MA_9EMA || tip.cross_3MA_18MA || tip.cross_9EMA_18MA) ? `
    <hr/>
    <div class="section">MA Cross</div>
    ${{tip.cross_3MA_9EMA  ? `<div class="row"><span class="label">3MA/9EMA</span><span class="val ${{tip.cross_3MA_9EMA.includes('↑') ? 'green' : 'red'}}">${{tip.cross_3MA_9EMA}}</span></div>` : ''}}
    ${{tip.cross_3MA_18MA  ? `<div class="row"><span class="label">3MA/18MA</span><span class="val ${{tip.cross_3MA_18MA.includes('↑') ? 'green' : 'red'}}">${{tip.cross_3MA_18MA}}</span></div>` : ''}}
    ${{tip.cross_9EMA_18MA ? `<div class="row"><span class="label">9EMA/18MA</span><span class="val ${{tip.cross_9EMA_18MA.includes('↑') ? 'green' : 'red'}}">${{tip.cross_9EMA_18MA}}</span></div>` : ''}}
    ` : ''}}
    ${{peakHtml}}
  `;
}});

window.addEventListener('resize', () => {{
  chart.applyOptions({{ width: mainEl.clientWidth, height: mainEl.clientHeight }});
  subChart.applyOptions({{ width: subEl.clientWidth, height: subEl.clientHeight }});
}});
</script>
</body>
</html>"""


class ChartHandler(http.server.BaseHTTPRequestHandler):
    html_content = None

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(ChartHandler.html_content.encode())

    def log_message(self, format, *args):
        pass


def main():
    print(f"Loading data from {CSV_PATH} ...")
    candles, ma3, ema9, ma18, markers, tooltips, available_dates, pct18ma = load_chart_data()
    print(f"Loaded {len(candles)} candles across {len(available_dates)} day(s): {available_dates}")

    ChartHandler.html_content = build_html(candles, ma3, ema9, ma18, markers, tooltips, available_dates, pct18ma)

    server = http.server.HTTPServer(("", PORT), ChartHandler)
    url = f"http://localhost:{PORT}"
    print(f"Chart ready at {url}")
    webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.server_close()


if __name__ == "__main__":
    main()
