"""Terminal, JSON, JSON-LD, Markdown, and Dark-Mode Interactive HTML Dossier reports."""

from __future__ import annotations

import html
import json
from typing import Any

from . import __version__
from .models import DetectorReading, IncidentVerdict, ReplaySummary
from .storage import build_jsonld_bundle


def _c(text: str, code: str, no_color: bool) -> str:
    if no_color:
        return text
    return f"\033[{code}m{text}\033[0m"


def _verdict_color(verdict: str) -> str:
    return {
        "URGENT": "91;1",
        "CRITICAL_HARD_GATE": "91;1",
        "TELEMETRY_BLIND_SPOT": "93;1",
        "ELEVATED": "93;1",
        "WHISPER": "96",
        "QUIET": "92",
    }.get(verdict, "0")


def render_text_report(
    verdicts: list[IncidentVerdict],
    no_color: bool = False,
    title: str = "Digital Sixth Sense — Alarm Court Verdict",
) -> str:
    lines: list[str] = []
    lines.append(_c(f"=== {title} (v{__version__}) ===", "96;1", no_color))
    lines.append(
        _c(
            "Quietly noticing the subtle drift static thresholds sleep right through.",
            "2",
            no_color,
        )
    )
    lines.append("")

    for v in verdicts:
        badge = _c(f"[{v.verdict}]", _verdict_color(v.verdict), no_color)
        lines.append(
            f"{badge} hyperedge={_c(v.hyperedge, '1', no_color)}  "
            f"priority={v.priority_score:.1f}/100  state={v.hysteresis_state}  id={v.incident_id}"
        )
        lines.append(
            f"  Votes: raw={v.raw_votes:.2f} -> effective={v.effective_votes:.2f} "
            f"(discounted {v.duplicate_discount_saved:.2f} redundant) | "
            f"missing_streams={v.missing_telemetry_streams}"
        )
        lines.append(
            f"  Fuzzy: drift={v.fuzzy.drift_strength:.2f}, "
            f"corroboration={v.fuzzy.corroboration:.2f}, "
            f"persistence={v.fuzzy.persistence:.2f}"
        )
        lines.append(f"  Note:  {v.explanation}")
        for s in v.contributing_streams[:4]:
            adwin_tag = "ADWIN!" if s.adwin_drift else "steady"
            val_str = f"{s.latest_value:.2f}" if s.latest_value is not None else "MISSING"
            lines.append(
                f"    - {s.service}.{s.metric} ({s.sensor_id}): val={val_str} | "
                f"MAD-z={s.mad_z:+.2f} | CUSUM+={s.cusum_pos:.1f} | {adwin_tag} | "
                f"vote={s.raw_vote:.2f}*{s.discount_factor:.2f}={s.effective_vote:.2f}"
            )
        lines.append("  Checks:")
        for chk in v.recommended_checks:
            lines.append(f"    * {chk}")
        lines.append("")

    return "\n".join(lines)


def render_markdown_report(verdicts: list[IncidentVerdict]) -> str:
    lines = [
        f"# Digital Sixth Sense — Alarm Court Dossier (v{__version__})",
        "",
        "| Incident ID | Hyperedge | Verdict | Priority | State | Raw Votes | Effective Votes | Discounted |",
        "|---|---|---|---:|---|---:|---:|---:|",
    ]
    for v in verdicts:
        lines.append(
            f"| `{v.incident_id}` | `{v.hyperedge}` | **{v.verdict}** | {v.priority_score:.1f} | "
            f"`{v.hysteresis_state}` | {v.raw_votes:.2f} | {v.effective_votes:.2f} | {v.duplicate_discount_saved:.2f} |"
        )
    lines.append("")
    for v in verdicts:
        lines.append(f"## {v.hyperedge} (`{v.incident_id}`)")
        lines.append(f"- **Verdict**: {v.verdict} ({v.priority_score:.1f}/100, {v.hysteresis_state})")
        lines.append(f"- **Explanation**: {v.explanation}")
        lines.append("- **Recommended Checks**:")
        for chk in v.recommended_checks:
            lines.append(f"  - {chk}")
        lines.append("")
    return "\n".join(lines)


def _svg_waveform(stream: DetectorReading, width: int = 340, height: int = 86) -> str:
    vals = stream.series_values
    if not vals:
        return "<svg width='340' height='86'></svg>"
    numeric = [v for v in vals if v is not None]
    if not numeric:
        return (
            f"<svg width='{width}' height='{height}' viewBox='0 0 {width} {height}'>"
            f"<text x='12' y='46' fill='#94a3b8' font-size='11'>MISSING_TELEMETRY (all buckets)</text></svg>"
        )
    vmin = min(numeric)
    vmax = max(numeric)
    span = max(vmax - vmin, 1e-6)
    pad_x, pad_y = 10.0, 12.0
    plot_w = width - 2 * pad_x
    plot_h = height - 2 * pad_y
    n = max(1, len(vals) - 1)

    gap_rects: list[str] = []
    segments: list[list[str]] = []
    current: list[str] = []

    for idx, v in enumerate(vals):
        x = pad_x + (idx / n) * plot_w
        if v is None:
            if current:
                segments.append(current)
                current = []
            bw = max(4.0, plot_w / max(1, len(vals)))
            gap_rects.append(
                f"<rect x='{x:.1f}' y='{pad_y:.1f}' width='{bw:.1f}' height='{plot_h:.1f}' "
                f"fill='rgba(251, 113, 133, 0.16)'/>"
            )
        else:
            y = pad_y + plot_h - ((v - vmin) / span) * plot_h
            current.append(f"{x:.1f},{y:.1f}")
    if current:
        segments.append(current)

    stroke_color = "#fb7185" if stream.adwin_drift else ("#38bdf8" if stream.raw_vote >= 0.35 else "#34d399")
    polylines = "".join(
        f"<polyline fill='none' stroke='{stroke_color}' stroke-width='2' points='{' '.join(seg)}'/>"
        for seg in segments
        if len(seg) >= 2
    )

    adwin_marker = ""
    if stream.adwin_drift and stream.adwin_changepoint_ts is not None and stream.series_timestamps:
        try:
            cp_idx = min(
                range(len(stream.series_timestamps)),
                key=lambda k: abs(stream.series_timestamps[k] - stream.adwin_changepoint_ts),
            )
            cx = pad_x + (cp_idx / n) * plot_w
            adwin_marker = (
                f"<line x1='{cx:.1f}' y1='{pad_y:.1f}' x2='{cx:.1f}' y2='{pad_y + plot_h:.1f}' "
                f"stroke='#facc15' stroke-width='1.5' stroke-dasharray='3,3'/>"
                f"<circle cx='{cx:.1f}' cy='{pad_y + 4:.1f}' r='3' fill='#facc15'/>"
            )
        except ValueError:
            adwin_marker = ""

    return (
        f"<svg width='{width}' height='{height}' viewBox='0 0 {width} {height}' "
        f"style='background:#0b1220;border-radius:8px;border:1px solid #1e293b;'>"
        f"{''.join(gap_rects)}{polylines}{adwin_marker}</svg>"
    )


def render_html_dossier(verdicts: list[IncidentVerdict], source_label: str = "demo-fixture") -> str:
    """Render dark-mode interactive HTML Multi-Stream Waveform & Fuzzy Court Dossier."""
    cards_html: list[str] = []
    for v in verdicts:
        v_cls = v.verdict.lower()
        streams_html: list[str] = []
        for s in v.contributing_streams:
            svg = _svg_waveform(s)
            val_txt = f"{s.latest_value:.2f}" if s.latest_value is not None else "MISSING"
            adwin_badge = (
                "<span class='pill pill-warn'>ADWIN Drift</span>"
                if s.adwin_drift
                else "<span class='pill pill-ok'>Stable Window</span>"
            )
            static_badge = (
                "<span class='pill pill-alert'>Static Tripped</span>"
                if s.static_threshold_tripped
                else "<span class='pill pill-muted'>Static Silent</span>"
            )
            streams_html.append(
                f"""
                <div class='stream-card'>
                  <div class='stream-head'>
                    <div>
                      <strong>{html.escape(s.service)}.{html.escape(s.metric)}</strong>
                      <span class='mono dim'>({html.escape(s.sensor_id)})</span>
                    </div>
                    <div class='pills'>{adwin_badge}{static_badge}</div>
                  </div>
                  {svg}
                  <div class='stream-metrics mono'>
                    <span>val={val_txt}</span>
                    <span>MAD-z={s.mad_z:+.2f}</span>
                    <span>CUSUM+={s.cusum_pos:.1f}</span>
                    <span>vote={s.raw_vote:.2f}&times;{s.discount_factor:.2f}={s.effective_vote:.2f}</span>
                  </div>
                </div>
                """
            )

        rules_html = "".join(
            f"<li><span class='mono'>{html.escape(k)}</span>: <strong>{val:.2f}</strong></li>"
            for k, val in v.fuzzy.rule_activations.items()
        )
        checks_html = "".join(f"<li>{html.escape(c)}</li>" for c in v.recommended_checks)

        cards_html.append(
            f"""
            <section class='edge-card' data-verdict='{html.escape(v_cls)}' data-edge='{html.escape(v.hyperedge.lower())}'>
              <div class='edge-header'>
                <div>
                  <span class='verdict-badge v-{html.escape(v_cls)}'>{html.escape(v.verdict)}</span>
                  <h2>{html.escape(v.hyperedge)}</h2>
                  <span class='mono dim'>{html.escape(v.incident_id)} &bull; {html.escape(v.hysteresis_state)}</span>
                </div>
                <div class='score-box'>
                  <div class='score-num'>{v.priority_score:.1f}</div>
                  <div class='score-lbl'>Fuzzy Priority</div>
                </div>
              </div>
              <p class='explanation'>{html.escape(v.explanation)}</p>
              <div class='fuzzy-bars'>
                <div><span>Drift Strength ({v.fuzzy.drift_strength:.2f})</span><div class='bar'><div style='width:{min(100, v.fuzzy.drift_strength * 100):.0f}%'></div></div></div>
                <div><span>Corroboration ({v.fuzzy.corroboration:.2f})</span><div class='bar'><div style='width:{min(100, v.fuzzy.corroboration * 100):.0f}%'></div></div></div>
                <div><span>Persistence ({v.fuzzy.persistence:.2f})</span><div class='bar'><div style='width:{min(100, v.fuzzy.persistence * 100):.0f}%'></div></div></div>
              </div>
              <div class='vote-summary mono'>
                Raw votes: <strong>{v.raw_votes:.2f}</strong> &rarr;
                Effective votes: <strong>{v.effective_votes:.2f}</strong>
                (Duplicate discount saved: <strong>{v.duplicate_discount_saved:.2f}</strong>)
              </div>
              <div class='streams-grid'>
                {''.join(streams_html)}
              </div>
              <div class='court-footer'>
                <div><h4>Active Mamdani Rules</h4><ul>{rules_html or '<li class="dim">None</li>'}</ul></div>
                <div><h4>Recommended Checks</h4><ul>{checks_html}</ul></div>
              </div>
            </section>
            """
        )

    total_edges = len(verdicts)
    armed_count = sum(1 for v in verdicts if v.hysteresis_state == "ARMED")
    saved_votes = sum(v.duplicate_discount_saved for v in verdicts)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Digital Sixth Sense — Multi-Stream Waveform &amp; Fuzzy Court Dossier</title>
  <style>
    :root {{
      --bg: #070b14; --panel: #0f172a; --card: #111c33; --border: #1e293b;
      --text: #e2e8f0; --dim: #94a3b8; --cyan: #38bdf8; --coral: #fb7185;
      --amber: #facc15; --emerald: #34d399;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 28px; background: var(--bg); color: var(--text);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      line-height: 1.5;
    }}
    .wrap {{ max-width: 1180px; margin: 0 auto; }}
    header {{
      display: flex; justify-content: space-between; align-items: flex-end;
      border-bottom: 1px solid var(--border); padding-bottom: 18px; margin-bottom: 22px;
      flex-wrap: wrap; gap: 12px;
    }}
    h1 {{ margin: 0; font-size: 1.7rem; color: #f8fafc; }}
    .tagline {{ color: var(--cyan); font-style: italic; margin-top: 4px; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 0.82rem; }}
    .dim {{ color: var(--dim); }}
    .kpi-row {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .kpi {{ background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 14px; }}
    .kpi .val {{ font-size: 1.5rem; font-weight: 700; color: var(--cyan); }}
    .controls {{ display: flex; gap: 10px; margin-bottom: 20px; flex-wrap: wrap; }}
    .controls input, .controls select {{
      background: var(--panel); color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 8px 12px; font-size: 0.9rem;
    }}
    .edge-card {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 14px;
      padding: 20px; margin-bottom: 20px;
    }}
    .edge-header {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; }}
    .edge-header h2 {{ margin: 6px 0 2px; font-size: 1.25rem; }}
    .score-box {{ text-align: right; background: var(--card); padding: 10px 16px; border-radius: 10px; border: 1px solid var(--border); }}
    .score-num {{ font-size: 1.6rem; font-weight: 800; color: var(--amber); }}
    .score-lbl {{ font-size: 0.75rem; color: var(--dim); text-transform: uppercase; }}
    .verdict-badge {{
      display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 0.75rem; font-weight: 700;
    }}
    .v-urgent, .v-critical_hard_gate {{ background: rgba(251,113,133,0.18); color: var(--coral); border: 1px solid var(--coral); }}
    .v-elevated, .v-telemetry_blind_spot {{ background: rgba(250,204,21,0.16); color: var(--amber); border: 1px solid var(--amber); }}
    .v-whisper {{ background: rgba(56,189,248,0.16); color: var(--cyan); border: 1px solid var(--cyan); }}
    .v-quiet {{ background: rgba(52,211,153,0.16); color: var(--emerald); border: 1px solid var(--emerald); }}
    .fuzzy-bars {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 14px 0; }}
    .bar {{ height: 8px; background: #1e293b; border-radius: 999px; overflow: hidden; margin-top: 4px; }}
    .bar > div {{ height: 100%; background: linear-gradient(90deg, var(--cyan), var(--coral)); }}
    .vote-summary {{ background: var(--card); padding: 8px 12px; border-radius: 8px; margin-bottom: 14px; }}
    .streams-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 12px; }}
    .stream-card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 12px; }}
    .stream-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; gap: 6px; }}
    .pills {{ display: flex; gap: 4px; }}
    .pill {{ font-size: 0.7rem; padding: 2px 7px; border-radius: 999px; }}
    .pill-warn {{ background: rgba(250,204,21,0.18); color: var(--amber); }}
    .pill-ok {{ background: rgba(52,211,153,0.16); color: var(--emerald); }}
    .pill-alert {{ background: rgba(251,113,133,0.18); color: var(--coral); }}
    .pill-muted {{ background: rgba(148,163,184,0.15); color: var(--dim); }}
    .stream-metrics {{ display: flex; justify-content: space-between; flex-wrap: wrap; gap: 6px; margin-top: 6px; color: var(--dim); }}
    .court-footer {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 14px; border-top: 1px solid var(--border); padding-top: 12px; }}
    .court-footer h4 {{ margin: 0 0 6px; font-size: 0.9rem; color: var(--cyan); }}
    .court-footer ul {{ margin: 0; padding-left: 18px; font-size: 0.88rem; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>Digital Sixth Sense &mdash; Fuzzy Court Dossier</h1>
        <div class="tagline">Notice the little signals before they become big problems.</div>
      </div>
      <div class="mono dim">v{__version__} &bull; source={html.escape(source_label)}</div>
    </header>
    <div class="kpi-row">
      <div class="kpi"><div class="val">{total_edges}</div><div class="dim">Hyperedges Watched</div></div>
      <div class="kpi"><div class="val">{armed_count}</div><div class="dim">Armed Incidents</div></div>
      <div class="kpi"><div class="val">{saved_votes:.2f}</div><div class="dim">Echo Votes Discounted</div></div>
    </div>
    <div class="controls">
      <input id="searchBox" type="search" placeholder="Filter hyperedge..." oninput="filterCards()" />
      <select id="verdictFilter" onchange="filterCards()">
        <option value="all">All verdicts</option>
        <option value="urgent">URGENT</option>
        <option value="elevated">ELEVATED</option>
        <option value="whisper">WHISPER</option>
        <option value="telemetry_blind_spot">TELEMETRY_BLIND_SPOT</option>
        <option value="quiet">QUIET</option>
      </select>
    </div>
    {''.join(cards_html)}
  </div>
  <script>
    function filterCards() {{
      const q = document.getElementById('searchBox').value.trim().toLowerCase();
      const vf = document.getElementById('verdictFilter').value;
      document.querySelectorAll('.edge-card').forEach(el => {{
        const edge = el.getAttribute('data-edge') || '';
        const v = el.getAttribute('data-verdict') || '';
        const okQ = !q || edge.includes(q);
        const okV = vf === 'all' || v === vf;
        el.style.display = (okQ && okV) ? '' : 'none';
      }});
    }}
  </script>
</body>
</html>
"""


def format_verdicts(
    verdicts: list[IncidentVerdict],
    fmt: str,
    no_color: bool = False,
    source_label: str = "local-stream",
) -> str:
    if fmt == "json":
        return json.dumps([v.to_dict() for v in verdicts], indent=2, sort_keys=True)
    if fmt == "jsonld":
        return json.dumps(build_jsonld_bundle(verdicts, source_label=source_label), indent=2, sort_keys=True)
    if fmt == "markdown":
        return render_markdown_report(verdicts)
    if fmt == "html":
        return render_html_dossier(verdicts, source_label=source_label)
    return render_text_report(verdicts, no_color=no_color)


def format_replay(summary: ReplaySummary, fmt: str, no_color: bool = False) -> str:
    if fmt in ("json", "jsonld"):
        return json.dumps(summary.to_dict(), indent=2, sort_keys=True)
    if fmt == "markdown":
        return (
            f"# Replay Evaluation\n\n"
            f"- Windows: {summary.total_windows}\n"
            f"- Precision: {summary.precision:.2%}\n"
            f"- Recall: {summary.recall:.2%}\n"
            f"- F1: {summary.f1:.2%}\n"
            f"- Static Baseline TP: {summary.static_baseline_tp}\n"
            f"- Early Lead (buckets): {summary.early_lead_buckets}\n"
        )
    header = _c("=== Digital Sixth Sense — Held-Out Replay ===", "96;1", no_color)
    return (
        f"{header}\n"
        f"Windows={summary.total_windows} | TP={summary.true_positives} | "
        f"FP={summary.false_positives} | FN={summary.false_negatives}\n"
        f"Precision={summary.precision:.2%} | Recall={summary.recall:.2%} | F1={summary.f1:.2%}\n"
        f"Static-threshold TP={summary.static_baseline_tp} | "
        f"Early lead advantage={summary.early_lead_buckets:.1f} buckets\n"
    )
