// WildChance chart kit — shared by /terminal/walls and /terminal/yearly (lightweight-charts 4.1.3).
//   WC.base(opts)            dark theme, zoom + scroll on (TradingView-like), crosshair
//   WC.awesome(bars) / WC.atr(bars)
//   WC.indicators(el, bars, prec, tf)   ONE pane: Awesome Oscillator histogram (right scale)
//                                       + ATR(14) line (left scale) — like an MT5 sub-window
//   WC.sync(charts, series, datas)      shared time axis + crosshair across panes
//   WC.nowButton(el, chart, n)          "⇥ now" when scrolled away from the latest bar
//   WC.legend(el, chart, series, prec)  OHLC + change readout that follows the crosshair
(function () {
  const LC = window.LightweightCharts;
  const dec = p => p >= 1000 ? 1 : p >= 100 ? 2 : p >= 10 ? 3 : 5;
  const fmt = (v, p) => v == null || isNaN(v) ? "—" : Number(v).toLocaleString(undefined,
    {minimumFractionDigits: dec(p ?? v), maximumFractionDigits: dec(p ?? v)});
  const fp = (v, prec) => v == null || isNaN(v) ? "—" : Number(v).toLocaleString(undefined,   // fixed decimals
    {minimumFractionDigits: prec, maximumFractionDigits: prec});

  function base(extra) {
    const o = {
      autoSize: true,
      layout: {background: {type: "solid", color: "#121821"}, textColor: "#7f8ea3", fontSize: 11,
               fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"},
      grid: {vertLines: {color: "#18212c"}, horzLines: {color: "#18212c"}},
      rightPriceScale: {borderColor: "#1f2a36", minimumWidth: 78},
      leftPriceScale: {borderColor: "#1f2a36"},
      timeScale: {borderColor: "#1f2a36", secondsVisible: false, rightOffset: 6},
      crosshair: {mode: LC.CrosshairMode.Normal},
      handleScroll: true, handleScale: true,              // drag, wheel, pinch — like TradingView
    };
    for (const k in (extra || {})) o[k] = (typeof extra[k] === "object" && !Array.isArray(extra[k]) && o[k])
      ? Object.assign({}, o[k], extra[k]) : extra[k];
    return o;
  }

  function sma(xs, n) {
    const out = []; let s = 0;
    xs.forEach((x, i) => { s += x; if (i >= n) s -= xs[i - n]; out.push(i >= n - 1 ? s / n : null); });
    return out;
  }
  function awesome(bars) {
    const med = bars.map(b => (b.h + b.l) / 2), f = sma(med, 5), s = sma(med, 34);
    const ao = med.map((_, i) => f[i] != null && s[i] != null ? f[i] - s[i] : null);
    return bars.map((b, i) => ao[i] == null ? null : {time: b.t, value: ao[i],
      color: i > 0 && ao[i - 1] != null && ao[i] < ao[i - 1] ? "#ff5c6c" : "#2bd47d"}).filter(Boolean);
  }
  function atr(bars, n = 14) {                          // Wilder RMA (TradingView default)
    const out = []; let a = null;
    bars.forEach((b, i) => {
      const tr = i ? Math.max(b.h - b.l, Math.abs(b.h - bars[i - 1].c), Math.abs(b.l - bars[i - 1].c)) : b.h - b.l;
      if (i < n) { a = (a ?? 0) + tr / n; if (i === n - 1) out.push({time: b.t, value: a}); }
      else { a = (a * (n - 1) + tr) / n; out.push({time: b.t, value: a}); }
    });
    return out;
  }

  function indicators(el, bars, prec, tf) {
    const chart = LC.createChart(el, base({
      leftPriceScale: {visible: true, borderColor: "#1f2a36", minimumWidth: 60},
      timeScale: {timeVisible: tf !== "1day" && tf !== "1week"},
    }));
    const pf = {type: "price", precision: prec, minMove: Math.pow(10, -prec)};
    const aoData = awesome(bars), atrData = atr(bars);
    const ao = chart.addHistogramSeries({priceScaleId: "right", priceFormat: pf, priceLineVisible: false, lastValueVisible: true});
    ao.setData(aoData);
    const at = chart.addLineSeries({priceScaleId: "left", color: "#4cc3ff", lineWidth: 2, priceFormat: pf,
                                    priceLineVisible: false, lastValueVisible: true});
    at.setData(atrData);
    const lg = document.createElement("div");
    lg.className = "wc-ind-legend";
    el.style.position = "relative"; el.appendChild(lg);
    const show = t => {
      const a = aoData.find(x => x.time === t) || aoData[aoData.length - 1];
      const r = atrData.find(x => x.time === t) || atrData[atrData.length - 1];
      lg.innerHTML = `<span style="color:#7f8ea3">AO 5,34</span> <span style="color:${a ? a.color : "#7f8ea3"}">${a ? fp(a.value, prec) : "—"}</span>` +
                     `&nbsp;&nbsp;<span style="color:#7f8ea3">ATR 14</span> <span style="color:#4cc3ff">${r ? fp(r.value, prec) : "—"}</span>`;
    };
    show(null);
    chart.subscribeCrosshairMove(p => show(p.time));
    return {chart, series: [ao, at], datas: [aoData, atrData], last: {ao: aoData[aoData.length - 1], prevAo: aoData[aoData.length - 2], atr: atrData[atrData.length - 1]}};
  }

  function sync(charts, series, datas) {
    let busy = false;
    charts.forEach(c => c.timeScale().subscribeVisibleLogicalRangeChange(r => {
      if (busy || !r) return; busy = true;
      charts.forEach(o => o !== c && o.timeScale().setVisibleLogicalRange(r)); busy = false;
    }));
    const valAt = (data, t) => { const d = data.find(x => x.time === t); return d ? (d.value ?? d.close) : undefined; };
    charts.forEach(c => c.subscribeCrosshairMove(p => charts.forEach((o, j) => {
      if (o === c) return;
      if (!p.time) { o.clearCrosshairPosition(); return; }
      const v = valAt(datas[j], p.time);
      if (v !== undefined) o.setCrosshairPosition(v, p.time, series[j]);
    })));
  }

  function nowButton(el, chart, nBars) {
    const b = document.createElement("button");
    b.className = "wc-now"; b.type = "button"; b.title = "Back to the latest bar"; b.textContent = "⇥ now";
    el.style.position = "relative"; el.appendChild(b);
    const upd = r => { b.style.display = r && r.to < nBars - 2 ? "block" : "none"; };
    chart.timeScale().subscribeVisibleLogicalRangeChange(upd);
    b.addEventListener("click", () => chart.timeScale().scrollToRealTime());
    upd(chart.timeScale().getVisibleLogicalRange());
    return b;
  }

  function legend(el, chart, series, bars, prec) {
    const lg = document.createElement("div");
    lg.className = "wc-legend"; el.style.position = "relative"; el.appendChild(lg);
    const byT = new Map(bars.map((b, i) => [b.time, i]));
    const show = t => {
      const i = byT.has(t) ? byT.get(t) : bars.length - 1, b = bars[i], p = bars[i - 1];
      if (!b) return;
      const ch = p ? (b.close / p.close - 1) * 100 : 0, c = b.close >= b.open ? "#2bd47d" : "#ff5c6c";
      lg.innerHTML = `O <span style="color:${c}">${fp(b.open, prec)}</span> H <span style="color:${c}">${fp(b.high, prec)}</span> ` +
                     `L <span style="color:${c}">${fp(b.low, prec)}</span> C <span style="color:${c}">${fp(b.close, prec)}</span> ` +
                     `<span style="color:${ch >= 0 ? "#2bd47d" : "#ff5c6c"}">${ch >= 0 ? "+" : ""}${ch.toFixed(2)}%</span>`;
    };
    show(null);
    chart.subscribeCrosshairMove(p => show(p.time));
  }

  window.WC = {base, awesome, atr, indicators, sync, nowButton, legend, dec, fmt, fp};
})();
