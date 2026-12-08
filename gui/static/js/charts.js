// Minimal SVG charts: grouped columns and lines, with hover tooltips and
// an optional table view. Thin marks, hairline grid, one y axis.

import { el, showTooltip, hideTooltip, fmtNumber } from "./ui.js";

const NS = "http://www.w3.org/2000/svg";

export function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2).toLowerCase(), value);
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

// Clean tick values for a linear axis from 0 (or a negative minimum) to max
export function linearTicks(min, max, count = 5) {
  if (max === min) max = min + 1;
  const span = max - min;
  const raw = span / count;
  const magnitude = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map(m => m * magnitude).find(s => span / s <= count) || raw;
  const start = Math.floor(min / step) * step;
  const ticks = [];
  for (let v = start; v <= max + step * 0.001; v += step) ticks.push(Number(v.toFixed(10)));
  if (ticks[ticks.length - 1] < max) ticks.push(ticks[ticks.length - 1] + step);
  return ticks;
}

function logTicks(min, max) {
  const ticks = [];
  for (let p = Math.floor(Math.log10(min)); p <= Math.ceil(Math.log10(max)); p++) ticks.push(Math.pow(10, p));
  return ticks;
}

function tickLabel(value, format) {
  if (format) return format(value);
  if (Math.abs(value) >= 10000) return `${fmtNumber(value / 1000)}K`;
  return fmtNumber(value, Number.isInteger(value) ? 0 : 1);
}

function frame(width, height, margin) {
  return { width, height, margin, plotW: width - margin.left - margin.right, plotH: height - margin.top - margin.bottom };
}

// Legend above the plot; always present for two or more series
export function legend(series, kind = "rect") {
  if (series.length < 2) return null;
  return el("div.legend", { style: { marginBottom: "8px" } },
    ...series.map(s => el("span.legend-item", {},
      el(`i.swatch${kind === "line" ? ".line" : ""}`, { style: { background: s.color } }), s.label)));
}

// Grouped columns. categories: x labels; series: [{label, color, values}]
export function columnChart({ categories, series, yLabel, format, height = 250, valueLabels = true, allowNegative = false }) {
  const f = frame(640, height, { top: 14, right: 8, bottom: 28, left: 46 });
  const values = series.flatMap(s => s.values).filter(v => v !== null && v !== undefined);
  const minValue = allowNegative ? Math.min(0, ...values) : 0;
  const ticks = linearTicks(minValue, Math.max(1e-9, ...values, 0));
  const yMin = ticks[0];
  const yMax = ticks[ticks.length - 1];
  const y = v => f.margin.top + f.plotH * (1 - (v - yMin) / (yMax - yMin));

  const root = svg("svg", { viewBox: `0 0 ${f.width} ${f.height}`, role: "img", "aria-label": yLabel || "Column chart" });
  for (const tick of ticks) {
    root.append(svg("line", { class: tick === 0 ? "axis" : "gridline", x1: f.margin.left, x2: f.width - f.margin.right, y1: y(tick), y2: y(tick) }),
      svg("text", { x: f.margin.left - 8, y: y(tick) + 4, "text-anchor": "end" }, tickLabel(tick, format)));
  }

  const band = f.plotW / categories.length;
  const groupW = band * 0.72;
  const barW = Math.min(24, (groupW - 2 * (series.length - 1)) / series.length);
  const totalW = barW * series.length + 2 * (series.length - 1);
  const container = el("div.chart");

  categories.forEach((category, ci) => {
    const x0 = f.margin.left + band * ci + (band - totalW) / 2;
    root.append(svg("text", { x: f.margin.left + band * ci + band / 2, y: f.height - 8, "text-anchor": "middle" }, category));

    series.forEach((s, si) => {
      const value = s.values[ci];
      if (value === null || value === undefined) return;
      const x = x0 + si * (barW + 2);
      const top = y(Math.max(0, value));
      const bottom = y(Math.min(0, value));
      const h = Math.max(value === 0 ? 0 : 1, bottom - top);
      const r = Math.min(4, h, barW / 2);
      // 4px rounded data-end, square at the baseline
      const d = value >= 0
        ? `M${x},${bottom} V${top + r} Q${x},${top} ${x + r},${top} H${x + barW - r} Q${x + barW},${top} ${x + barW},${top + r} V${bottom} Z`
        : `M${x},${top} V${bottom - r} Q${x},${bottom} ${x + r},${bottom} H${x + barW - r} Q${x + barW},${bottom} ${x + barW},${bottom - r} V${top} Z`;
      const mark = svg("path", { class: "mark", d, fill: s.color });
      const hit = svg("rect", { class: "hit", x: x - 1, y: f.margin.top, width: barW + 2, height: f.plotH, tabindex: "0",
        "aria-label": `${s.label}, ${category}: ${format ? format(value) : fmtNumber(value, 2)}` });
      const enter = event => {
        container.classList.add("hovering"); mark.classList.add("hover");
        showTooltip(event.clientX ? event : { clientX: hit.getBoundingClientRect().right, clientY: hit.getBoundingClientRect().top },
          category, [{ color: s.color, value: format ? format(value) : fmtNumber(value, 2), label: s.label }]);
      };
      const leave = () => { container.classList.remove("hovering"); mark.classList.remove("hover"); hideTooltip(); };
      hit.addEventListener("pointermove", enter);
      hit.addEventListener("pointerleave", leave);
      hit.addEventListener("focus", enter);
      hit.addEventListener("blur", leave);
      root.append(mark, hit);

      if (valueLabels && series.length <= 3 && barW >= 14) {
        root.append(svg("text", { class: "value", x: x + barW / 2, y: (value >= 0 ? top - 4 : bottom + 12), "text-anchor": "middle" },
          format ? format(value) : fmtNumber(value, value < 10 ? 1 : 0)));
      }
    });
  });

  container.append(legend(series), root);
  return container;
}

// Lines over a shared x axis. x: numeric positions; xLabels: their labels.
export function lineChart({ x, xLabels, series, yLabel, format, logY = false, height = 250, xTitle, markers = true, cursor = null, extraLayers = null }) {
  const f = frame(640, height, { top: 12, right: 14, bottom: xTitle ? 40 : 28, left: 52 });
  const values = series.flatMap(s => s.values).filter(v => v !== null && v !== undefined && (!logY || v > 0));
  let yScale, ticks;

  if (logY) {
    const lo = Math.max(1e-6, Math.min(...values));
    const hi = Math.max(lo * 10, ...values);
    ticks = logTicks(lo, hi);
    const a = Math.log10(ticks[0]);
    const b = Math.log10(ticks[ticks.length - 1]);
    yScale = v => f.margin.top + f.plotH * (1 - (Math.log10(v) - a) / (b - a));
  } else {
    ticks = linearTicks(0, Math.max(1e-9, ...values));
    const top = ticks[ticks.length - 1];
    yScale = v => f.margin.top + f.plotH * (1 - v / top);
  }

  const xMin = Math.min(...x);
  const xMax = Math.max(...x);
  // Inset so the first and last x labels are not clipped
  const inset = 26;
  const xScale = v => f.margin.left + inset + (xMax === xMin ? (f.plotW - 2 * inset) / 2 : (f.plotW - 2 * inset) * (v - xMin) / (xMax - xMin));

  const root = svg("svg", { viewBox: `0 0 ${f.width} ${f.height}`, role: "img", "aria-label": yLabel || "Line chart" });
  for (const tick of ticks) {
    root.append(svg("line", { class: "gridline", x1: f.margin.left, x2: f.width - f.margin.right, y1: yScale(tick), y2: yScale(tick) }),
      svg("text", { x: f.margin.left - 8, y: yScale(tick) + 4, "text-anchor": "end" }, tickLabel(tick, format)));
  }
  root.append(svg("line", { class: "axis", x1: f.margin.left, x2: f.width - f.margin.right, y1: f.margin.top + f.plotH, y2: f.margin.top + f.plotH }));

  (xLabels || x).forEach((label, i) => {
    if (xLabels === null) return;
    root.append(svg("text", { x: xScale(x[i]), y: f.margin.top + f.plotH + 18, "text-anchor": "middle" }, label));
  });
  if (xTitle) root.append(svg("text", { x: f.margin.left + f.plotW / 2, y: f.height - 4, "text-anchor": "middle" }, xTitle));

  if (extraLayers) extraLayers(root, { xScale, yScale, f });

  for (const s of series) {
    const points = s.values.map((v, i) => [v, i]).filter(([v]) => v !== null && v !== undefined && (!logY || v > 0));
    if (!points.length) continue;
    const d = points.map(([v, i], k) => `${k ? "L" : "M"}${xScale(x[i]).toFixed(1)},${yScale(v).toFixed(1)}`).join(" ");
    root.append(svg("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    if (markers) {
      for (const [v, i] of points) {
        root.append(svg("circle", { cx: xScale(x[i]), cy: yScale(v), r: 4, fill: s.color, stroke: "#fff", "stroke-width": 2 }));
      }
    }
  }

  const cursorLine = svg("line", { class: "axis", y1: f.margin.top, y2: f.margin.top + f.plotH, x1: 0, x2: 0, stroke: "#8b8b86", visibility: "hidden" });
  root.append(cursorLine);

  if (cursor !== null) {
    root.append(svg("line", { x1: xScale(cursor), x2: xScale(cursor), y1: f.margin.top, y2: f.margin.top + f.plotH, stroke: "#1c1c1e", "stroke-width": 1.5 }));
  }

  // Crosshair: snap to the nearest x and list every series there
  const overlay = svg("rect", { class: "hit", x: f.margin.left, y: f.margin.top, width: f.plotW, height: f.plotH });
  overlay.addEventListener("pointermove", event => {
    const box = root.getBoundingClientRect();
    const px = (event.clientX - box.left) * (f.width / box.width);
    let best = 0;
    x.forEach((v, i) => { if (Math.abs(xScale(v) - px) < Math.abs(xScale(x[best]) - px)) best = i; });
    cursorLine.setAttribute("visibility", "visible");
    cursorLine.setAttribute("x1", xScale(x[best]));
    cursorLine.setAttribute("x2", xScale(x[best]));
    showTooltip(event, xLabels ? `${xTitle ? xTitle + " " : ""}${xLabels[best]}` : `${xTitle || "x"} ${fmtNumber(x[best])}`,
      series.filter(s => s.values[best] !== null && s.values[best] !== undefined)
        .map(s => ({ color: s.color, value: format ? format(s.values[best]) : fmtNumber(s.values[best], 2), label: s.label })));
  });
  overlay.addEventListener("pointerleave", () => { cursorLine.setAttribute("visibility", "hidden"); hideTooltip(); });
  root.append(overlay);

  return el("div.chart", {}, legend(series, "line"), root);
}

// The table view behind a chart
export function dataTable(columns, rows) {
  return el("div.table-wrap.chart-table", {}, el("table.data", {},
    el("thead", {}, el("tr", {}, ...columns.map(c => el(`th${c.num ? ".num" : ""}`, { text: c.label })))),
    el("tbody", {}, ...rows.map(row => el("tr", {}, ...columns.map(c =>
      el(`td${c.num ? ".num" : ""}`, { text: c.format ? c.format(row[c.key], row) : (row[c.key] ?? "–") })))))));
}

// A chart with a title, subtitle and a Chart / Table switch
export function chartPanel(title, subtitle, chartNode, tableNode) {
  const body = el("div.panel-body", {}, chartNode);
  let showingTable = false;
  const button = el("button.btn.small.ghost", {
    type: "button",
    onClick: () => {
      showingTable = !showingTable;
      body.replaceChildren(showingTable ? tableNode : chartNode);
      button.textContent = showingTable ? "Chart" : "Table";
    }
  }, "Table");

  return el("div.panel", {},
    el("div.panel-head", {}, el("div", {}, el("h3", { text: title }),
      subtitle ? el("div.chart-sub", { style: { margin: "2px 0 0" }, text: subtitle }) : null),
      el("div.spacer"), tableNode ? button : null),
    body);
}
