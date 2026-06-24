#!/usr/bin/env python3
"""
Update a self-contained MemLens dashboard HTML from a MemLens CSV.

Usage:
  python3 update_memlens_dashboard.py [input.csv] [-o output.html]
  python3 update_memlens_dashboard.py --latest [-o output.html]
  python3 update_memlens_dashboard.py --verify output.html [input.csv]

Defaults:
  - If input.csv is omitted, use latest memlens-*.csv in this script's directory.
  - Output defaults to ./memlens_dashboard.html.

Version consistency:
  The generated HTML embeds MEMLENS_DASHBOARD_META with generator version, source
  CSV path/size/mtime/sha256, schema hash, row count, data range, bucket size,
  and generated_at. --verify compares the HTML metadata with the current CSV.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import statistics
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GENERATOR_NAME = "memlens-dashboard-updater"
GENERATOR_VERSION = "0.3.1"
CHARTJS_VERSION = "4.4.0"
CHARTJS_URL = f"https://cdn.jsdelivr.net/npm/chart.js@{CHARTJS_VERSION}/dist/chart.umd.min.js"
CHARTJS_CACHE = Path("/tmp/chart.umd.min.js")
DEFAULT_CAPACITIES = [32, 48, 64, 96, 128]
EXPECTED_COLUMNS = [
    "timestamp", "total_gb", "used_gb", "available_gb", "used_pct",
    "commit_total_gb", "commit_limit_gb", "commit_pct",
    "pagefile_used_gb", "pagefile_total_gb", "pagefile_pct",
    "hard_faults_per_sec", "memory_compression_gb", "top_processes",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def schema_hash(columns: list[str] | None) -> str:
    return hashlib.sha256(("|".join(columns or [])).encode("utf-8")).hexdigest()


def parse_ts(s: str) -> datetime:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            pass
    raise ValueError(f"Unsupported timestamp: {s!r}")


def read_rows(csv_path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    rows: list[dict[str, Any]] = []
    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        columns = reader.fieldnames or []
        missing = [c for c in EXPECTED_COLUMNS if c not in columns]
        if missing:
            raise SystemExit(f"Missing expected columns: {missing}\nColumns: {columns}")
        for row in reader:
            try:
                ts = parse_ts(row["timestamp"])
                rows.append({
                    "ts": ts,
                    "timestamp": row["timestamp"][:19],
                    "total": float(row["total_gb"]),
                    "used": float(row["used_gb"]),
                    "avail": float(row["available_gb"]),
                    "used_pct": float(row["used_pct"]),
                    "commit_total": float(row["commit_total_gb"]),
                    "commit_limit": float(row["commit_limit_gb"]),
                    "commit_pct": float(row["commit_pct"]),
                    "pf": float(row["pagefile_used_gb"]),
                    "pf_total": float(row["pagefile_total_gb"]),
                    "pf_pct": float(row["pagefile_pct"]),
                    "faults": float(row["hard_faults_per_sec"]),
                    "comp": float(row["memory_compression_gb"]),
                    "top": row.get("top_processes", ""),
                })
            except Exception:
                # Skip partial row while MemLens is appending.
                continue
    if not rows:
        raise SystemExit(f"No valid rows read from {csv_path}")
    return rows, columns


def median_interval_seconds(rows: list[dict[str, Any]]) -> float:
    if len(rows) < 2:
        return 30.0
    intervals = [(b["ts"] - a["ts"]).total_seconds() for a, b in zip(rows, rows[1:])]
    intervals = [x for x in intervals if 0 < x < 3600]
    return statistics.median(intervals) if intervals else 30.0


def parse_top_procs(s: str) -> list[tuple[str, float, float]]:
    out: list[tuple[str, float, float]] = []
    for tok in s.split("|"):
        parts = tok.split("=")
        if len(parts) >= 3:
            try:
                out.append((parts[0], float(parts[1]), float(parts[2])))
            except ValueError:
                pass
    return out


def bucketize(rows: list[dict[str, Any]], bucket_min: int) -> dict[str, list[Any]]:
    buckets: dict[datetime, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        b = row["ts"].replace(minute=(row["ts"].minute // bucket_min) * bucket_min, second=0)
        buckets[b].append(row)

    labels: list[str] = []
    used_pct: list[float] = []
    commit_pct: list[float] = []
    pagefile: list[float] = []
    faults: list[float] = []
    comp: list[float] = []
    kicad: list[float] = []
    vmmem: list[float] = []
    chrome: list[float] = []
    opencode: list[float] = []

    for b in sorted(buckets):
        items = buckets[b]
        n = len(items)
        labels.append(b.strftime("%Y-%m-%d %H:%M:%S"))
        used_pct.append(round(sum(x["used_pct"] for x in items) / n, 2))
        commit_pct.append(round(sum(x["commit_pct"] for x in items) / n, 2))
        pagefile.append(round(sum(x["pf"] for x in items) / n, 2))
        faults.append(round(sum(x["faults"] for x in items) / n, 2))
        comp.append(round(sum(x["comp"] for x in items) / n, 2))

        sums = {"kicad": 0.0, "vmmem": 0.0, "chrome": 0.0, "opencode": 0.0}
        for name, ws_mb, _commit_mb in parse_top_procs(items[-1]["top"]):
            low = name.lower()
            if "kicad" in low:
                sums["kicad"] += ws_mb
            elif "vmmemwsl" in low:
                sums["vmmem"] += ws_mb
            elif "chrome" in low:
                sums["chrome"] += ws_mb
            elif "opencode" in low:
                sums["opencode"] += ws_mb
        kicad.append(round(sums["kicad"], 1))
        vmmem.append(round(sums["vmmem"], 1))
        chrome.append(round(sums["chrome"], 1))
        opencode.append(round(sums["opencode"], 1))

    return {
        "labels": labels,
        "used_pct": used_pct,
        "commit_pct": commit_pct,
        "pagefile_gb": pagefile,
        "faults": faults,
        "comp_gb": comp,
        "kicad_mb": kicad,
        "vmmem_mb": vmmem,
        "chrome_mb": chrome,
        "opencode_mb": opencode,
    }


def hours_count_pct(rows: list[dict[str, Any]], interval: float, pred) -> tuple[float, int, float]:
    count = sum(1 for x in rows if pred(x))
    return round(count * interval / 3600, 2), count, round(count / len(rows) * 100, 1)


def projection_for_capacities(rows: list[dict[str, Any]], capacities: list[int], interval: float) -> list[dict[str, Any]]:
    out = []
    for cap in capacities:
        pcts = [x["used"] / cap * 100 for x in rows]
        min_avail = min(cap - x["used"] for x in rows)
        h85 = round(sum(1 for p in pcts if p >= 85) * interval / 3600, 2)
        h90 = round(sum(1 for p in pcts if p >= 90) * interval / 3600, 2)
        peak_pct = max(pcts)
        headroom_req = max(8.0, cap * 0.125)
        if peak_pct > 100 or min_avail < 0:
            verdict = "불가능"
        elif h90 > 0 or peak_pct >= 90 or min_avail < 4:
            verdict = "위험"
        elif h85 > 0 or peak_pct >= 85 or min_avail < headroom_req:
            verdict = "부족"
        elif peak_pct <= 75 and h85 == 0 and min_avail >= headroom_req:
            verdict = "권장"
        else:
            verdict = "가능"
        out.append({
            "ram_gb": cap,
            "peak_used_pct": round(peak_pct, 1),
            "min_avail_gb": round(min_avail, 1),
            "hours_ge_85": h85,
            "hours_ge_90": h90,
            "headroom_req_gb": round(headroom_req, 1),
            "verdict": verdict,
        })
    return out


def choose_recommendation(projection: list[dict[str, Any]]) -> dict[str, Any]:
    # First capacity that clears the general interactive-workstation criteria.
    for row in projection:
        if row["verdict"] == "권장":
            idx = projection.index(row)
            long_term = projection[min(idx + 1, len(projection) - 1)]
            return {"recommended_gb": row["ram_gb"], "long_term_gb": long_term["ram_gb"], "basis": "peak<=75%, 85%+ 체류 0h, 최소 여유>=max(8GB, RAM 12.5%)"}
    # Fallback: largest capacity.
    row = projection[-1]
    return {"recommended_gb": row["ram_gb"], "long_term_gb": row["ram_gb"], "basis": "제공된 후보 중 일반 기준을 완전히 만족하는 용량 없음"}


def steep_events(rows: list[dict[str, Any]], drop_gb: float = 3.0) -> list[dict[str, Any]]:
    events = []
    for a, b in zip(rows, rows[1:]):
        drop = a["used"] - b["used"]
        if drop >= drop_gb:
            events.append({
                "from": a["timestamp"], "to": b["timestamp"], "drop_gb": round(drop, 2),
                "used_from": a["used_pct"], "used_to": b["used_pct"],
                "faults_from": round(a["faults"], 1), "faults_to": round(b["faults"], 1),
                "pf_from": a["pf"], "pf_to": b["pf"],
            })
    return events


def build_summary(rows: list[dict[str, Any]], capacities: list[int], interval: float) -> dict[str, Any]:
    max_used = max(rows, key=lambda x: x["used"])
    max_used_pct = max(rows, key=lambda x: x["used_pct"])
    min_avail = min(rows, key=lambda x: x["avail"])
    max_commit = max(rows, key=lambda x: x["commit_pct"])
    max_pf = max(rows, key=lambda x: x["pf"])
    max_faults = max(rows, key=lambda x: x["faults"])
    h85, _c85, p85 = hours_count_pct(rows, interval, lambda x: x["used_pct"] >= 85)
    h88, _c88, p88 = hours_count_pct(rows, interval, lambda x: x["used_pct"] >= 88)
    h90, _c90, p90 = hours_count_pct(rows, interval, lambda x: x["used_pct"] >= 90)
    ha6, _ca6, pa6 = hours_count_pct(rows, interval, lambda x: x["avail"] <= 6)
    ha5, _ca5, pa5 = hours_count_pct(rows, interval, lambda x: x["avail"] <= 5)
    projection = projection_for_capacities(rows, capacities, interval)
    recommendation = choose_recommendation(projection)
    return {
        "range": f"{rows[0]['timestamp']} ~ {rows[-1]['timestamp']}",
        "samples": len(rows),
        "total_gb": rows[0]["total"],
        "peak_used_gb": max_used["used"],
        "peak_used_time": max_used["timestamp"],
        "peak_used_pct": max_used_pct["used_pct"],
        "peak_used_pct_time": max_used_pct["timestamp"],
        "min_avail_gb": min_avail["avail"],
        "min_avail_time": min_avail["timestamp"],
        "max_commit_pct": max_commit["commit_pct"],
        "max_commit_time": max_commit["timestamp"],
        "max_pf_gb": max_pf["pf"],
        "max_pf_time": max_pf["timestamp"],
        "max_faults": max_faults["faults"],
        "max_faults_time": max_faults["timestamp"],
        "hours_ge_85": h85, "pct_ge_85": p85,
        "hours_ge_88": h88, "pct_ge_88": p88,
        "hours_ge_90": h90, "pct_ge_90": p90,
        "hours_avail_le_6": ha6, "pct_avail_le_6": pa6,
        "hours_avail_le_5": ha5, "pct_avail_le_5": pa5,
        "projection": projection,
        "recommendation": recommendation,
        "steep_events": steep_events(rows),
        "recommendation_short": f"일반 기준상 권장 용량은 {recommendation['recommended_gb']}GB, 장기 여유안은 {recommendation['long_term_gb']}GB입니다.",
        "recommendation_caveat": "이 권장은 CSV의 절대 사용량을 다른 RAM 용량에 투영한 것입니다. 모든 앱 종료 원인을 단정하려면 이벤트 로그나 crash dump가 추가로 필요합니다.",
        "source_note": "공식 출처 기반 가로선은 commit 75%/100%만 표시합니다. working set trim, hard faults 정상 범위, memory compression 한도는 Microsoft가 공개한 정량 기준이 없어 표시하지 않습니다.",
    }


def auto_markers(data: dict[str, list[Any]], summary: dict[str, Any]) -> list[dict[str, str]]:
    markers = [
        {"label": f"Peak faults {int(summary['max_faults']):,}/s\n{summary['max_faults_time'][:16]}", "time": summary["max_faults_time"], "color": "#ff6b6b"},
        {"label": f"Peak used {summary['peak_used_pct']}%\n{summary['peak_used_pct_time'][:16]}", "time": summary["peak_used_pct_time"], "color": "#ff9ff3"},
    ]
    if summary["steep_events"]:
        e = max(summary["steep_events"], key=lambda x: x["drop_gb"])
        markers.append({"label": f"Memory reclaim\n-{e['drop_gb']}GB", "time": e["to"], "color": "#feca57"})
    return markers


def fetch_chartjs() -> str:
    if not CHARTJS_CACHE.exists() or CHARTJS_CACHE.stat().st_size < 100_000:
        urllib.request.urlretrieve(CHARTJS_URL, CHARTJS_CACHE)
    return CHARTJS_CACHE.read_text(encoding="utf-8")


def default_output() -> Path:
    return Path.cwd() / "memlens_dashboard.html"


def find_latest_csv(search_dir: Path) -> Path:
    candidates = sorted(search_dir.glob("memlens-*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise SystemExit(f"No memlens-*.csv found in {search_dir}")
    return candidates[0]


def html_escape_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


HTML_TEMPLATE = r'''<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>MemLens Dashboard — RAM capacity analysis</title>
<style>
  body { background:#0f1115; color:#e6e6e6; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; margin:0; padding:20px; }
  h1 { font-size:18px; font-weight:600; margin:0 0 4px 0; }
  .sub { color:#888; font-size:12px; margin-bottom:16px; line-height:1.45; }
  .stats { display:grid; grid-template-columns:repeat(6,1fr); gap:8px; margin-bottom:16px; }
  .stat,.panel,.analysis,.meta { background:#1a1d23; border:1px solid #2a2d35; border-radius:8px; }
  .stat { padding:10px; }
  .stat .label { font-size:10px; color:#888; text-transform:uppercase; letter-spacing:.5px; }
  .stat .value { font-size:18px; font-weight:600; color:#fff; margin-top:4px; }
  .stat .unit { font-size:11px; color:#888; margin-left:2px; }
  .analysis,.meta { padding:16px; margin-bottom:16px; }
  .analysis h2,.meta h2 { font-size:14px; margin:0 0 10px 0; color:#d0d0d0; }
  .cards { display:grid; grid-template-columns:1.3fr 1fr 1fr; gap:12px; margin-top:10px; }
  .card { background:#242832; border:1px solid #30343d; border-radius:8px; padding:12px; }
  .card.good { border-color:#48dbfb; } .card.warn { border-color:#feca57; } .card.bad { border-color:#ff6b6b; }
  .card .title { color:#aaa; font-size:11px; text-transform:uppercase; letter-spacing:.5px; }
  .card .big { color:#fff; font-size:24px; font-weight:700; margin:4px 0; }
  .card .desc { color:#aaa; font-size:12px; line-height:1.45; }
  table { border-collapse:collapse; width:100%; font-size:12px; margin-top:10px; }
  th,td { border-bottom:1px solid #30343d; padding:7px 8px; text-align:right; }
  th:first-child,td:first-child { text-align:left; }
  th { color:#aaa; font-weight:600; }
  .verdict-good { color:#48dbfb; font-weight:600; } .verdict-warn { color:#feca57; font-weight:600; } .verdict-bad { color:#ff6b6b; font-weight:600; }
  .note,.meta-grid { color:#888; font-size:11px; line-height:1.5; margin-top:10px; }
  .meta-grid { display:grid; grid-template-columns:160px 1fr; gap:4px 10px; word-break:break-all; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-bottom:16px; }
  .panel { position:relative; padding:16px; }
  .panel h2 { font-size:13px; font-weight:600; margin:0 0 12px 0; color:#c0c0c0; display:flex; justify-content:space-between; align-items:center; gap:12px; }
  .chart-wrap { position:relative; width:100%; height:240px; }
  canvas { display:block; width:100% !important; height:100% !important; }
  .toggle { display:flex; align-items:center; gap:6px; font-size:11px; color:#888; cursor:pointer; user-select:none; white-space:nowrap; }
  .src { color:#48dbfb; font-size:9px; }
  .event-list { color:#aaa; font-size:11px; line-height:1.55; max-height:120px; overflow:auto; margin-top:8px; }
</style>
<script>
__CHARTJS__
</script>
</head>
<body>
<h1>MemLens Dashboard — RAM capacity analysis</h1>
<div class="sub">Source: <span id="source-path"></span> · <span id="range"></span> · <span id="bucket"></span>분 단위 다운샘플 · generator <span id="gen-version"></span></div>

<div class="stats">
  <div class="stat"><div class="label">Peak used%</div><div class="value" id="s-used">—</div></div>
  <div class="stat"><div class="label">Min available</div><div class="value" id="s-avail">—</div></div>
  <div class="stat"><div class="label">Peak commit%</div><div class="value" id="s-commit">—</div></div>
  <div class="stat"><div class="label">Peak pagefile</div><div class="value" id="s-pf">—</div></div>
  <div class="stat"><div class="label">Peak faults/s</div><div class="value" id="s-faults">—</div></div>
  <div class="stat"><div class="label">Peak KiCad</div><div class="value" id="s-kicad">—</div></div>
</div>

<div class="analysis">
  <h2>RAM 용량 추천 — CSV 기반 일반 산정</h2>
  <div class="cards">
    <div class="card bad"><div class="title">현재 장비</div><div class="big" id="a-current">—</div><div class="desc" id="a-current-desc">—</div></div>
    <div class="card good"><div class="title">권장 용량</div><div class="big" id="a-rec">—</div><div class="desc" id="a-rec-desc">—</div></div>
    <div class="card good"><div class="title">장기 여유안</div><div class="big" id="a-long">—</div><div class="desc">작업량 증가, 브라우저 탭 증가, EDA/빌드 도구 동시 실행을 감안한 상위 후보입니다.</div></div>
  </div>
  <table id="projection-table"></table>
  <div class="note" id="analysis-note"></div>
  <div class="event-list" id="event-list"></div>
</div>

<div class="grid">
  <div class="panel"><h2><span>RAM used% + commit%</span><label class="toggle"><input type="checkbox" id="tgl-commit" checked><span>Commit 가로선</span><span class="src">Microsoft Learn/TechNet</span></label></h2><div class="chart-wrap"><canvas id="c1"></canvas></div></div>
  <div class="panel"><h2><span>Pagefile used (GB) + memory compression (GB)</span></h2><div class="chart-wrap"><canvas id="c2"></canvas></div></div>
  <div class="panel"><h2><span>Hard faults /s (로그 축)</span></h2><div class="chart-wrap"><canvas id="c3"></canvas></div></div>
  <div class="panel"><h2><span>Top working set by process (GB)</span></h2><div class="chart-wrap"><canvas id="c4"></canvas></div></div>
</div>

<div class="meta">
  <h2>버전 / 정합성 메타데이터</h2>
  <div class="meta-grid" id="meta-grid"></div>
</div>

<script>
window.MEMLENS_DASHBOARD_META = __META__;
const D = __DATA__;
const S = __SUMMARY__;
const MARKERS = __MARKERS__;
const T = __THRESHOLDS__;
const M = window.MEMLENS_DASHBOARD_META;

document.getElementById('source-path').textContent = M.source_csv;
document.getElementById('range').textContent = S.range;
document.getElementById('bucket').textContent = M.bucket_min;
document.getElementById('gen-version').textContent = M.generator_version;
document.getElementById('s-used').innerHTML = S.peak_used_pct + '<span class="unit">%</span>';
document.getElementById('s-avail').innerHTML = S.min_avail_gb + '<span class="unit">GB</span>';
document.getElementById('s-commit').innerHTML = S.max_commit_pct + '<span class="unit">%</span>';
document.getElementById('s-pf').innerHTML = S.max_pf_gb + '<span class="unit">GB</span>';
document.getElementById('s-faults').innerHTML = Math.round(S.max_faults).toLocaleString();
document.getElementById('s-kicad').innerHTML = (Math.max(...D.kicad_mb)/1024).toFixed(1) + '<span class="unit">GB</span>';

document.getElementById('a-current').textContent = S.total_gb + 'GB / peak ' + S.peak_used_pct + '%';
document.getElementById('a-current-desc').textContent = '85% 이상 ' + S.hours_ge_85 + 'h, 최소 여유 ' + S.min_avail_gb + 'GB.';
document.getElementById('a-rec').textContent = S.recommendation.recommended_gb + ' GB';
document.getElementById('a-rec-desc').textContent = S.recommendation.basis;
document.getElementById('a-long').textContent = S.recommendation.long_term_gb + ' GB';

const pt = document.getElementById('projection-table');
pt.innerHTML = '<thead><tr><th>물리 RAM</th><th>피크 사용률 예상</th><th>최소 여유 예상</th><th>여유 요구</th><th>85% 이상</th><th>90% 이상</th><th>판정</th></tr></thead>' +
  '<tbody>' + S.projection.map(r => {
    const cls = (r.verdict === '권장' || r.verdict === '가능') ? 'verdict-good' : (r.verdict === '위험' || r.verdict === '부족' ? 'verdict-warn' : 'verdict-bad');
    return '<tr><td>' + r.ram_gb + ' GB</td><td>' + r.peak_used_pct + '%</td><td>' + r.min_avail_gb + ' GB</td><td>' + r.headroom_req_gb + ' GB</td><td>' + r.hours_ge_85 + ' h</td><td>' + r.hours_ge_90 + ' h</td><td class="' + cls + '">' + r.verdict + '</td></tr>';
  }).join('') + '</tbody>';
document.getElementById('analysis-note').textContent = S.recommendation_short + ' ' + S.recommendation_caveat + ' ' + S.source_note;
document.getElementById('event-list').innerHTML = '<b>급격한 메모리 회수 후보:</b><br>' + S.steep_events.map(e => e.from + ' → ' + e.to + ': used ' + e.used_from + '%→' + e.used_to + '%, ' + e.drop_gb + 'GB 감소, faults ' + Math.round(e.faults_from).toLocaleString() + '→' + Math.round(e.faults_to).toLocaleString() + '/s, pagefile ' + e.pf_from + '→' + e.pf_to + 'GB').join('<br>');

document.getElementById('meta-grid').innerHTML = Object.entries(M).map(([k,v]) => '<div>' + k + '</div><div>' + String(v) + '</div>').join('');

const markerPlugin = { id:'markers', afterDatasetsDraw(chart) { const {ctx,chartArea,scales}=chart; MARKERS.forEach(m=>{ const x=scales.x.getPixelForValue(m.time); if(x<chartArea.left||x>chartArea.right)return; ctx.save(); ctx.strokeStyle=m.color; ctx.lineWidth=1; ctx.setLineDash([4,4]); ctx.beginPath(); ctx.moveTo(x,chartArea.top); ctx.lineTo(x,chartArea.bottom); ctx.stroke(); ctx.setLineDash([]); ctx.fillStyle=m.color; ctx.font='10px sans-serif'; m.label.split('\n').forEach((line,i)=>ctx.fillText(line,x+4,chartArea.top+12+i*12)); ctx.restore(); }); } };

const syncCursorState = { index: null };
const syncCursorPlugin = { id:'syncCursor', afterDraw(chart) { if(syncCursorState.index === null) return; const {ctx,chartArea,scales}=chart; const x=scales.x.getPixelForValue(syncCursorState.index); if(x<chartArea.left||x>chartArea.right) return; ctx.save(); ctx.strokeStyle='rgba(255,255,255,0.55)'; ctx.lineWidth=1; ctx.setLineDash([2,3]); ctx.beginPath(); ctx.moveTo(x,chartArea.top); ctx.lineTo(x,chartArea.bottom); ctx.stroke(); ctx.restore(); } };
function firstVisibleDatasetIndex(chart) { for(let i=0;i<chart.data.datasets.length;i++) { if(chart.isDatasetVisible(i)) return i; } return null; }
function syncCursorToIndex(index) { syncCursorState.index = index; charts.forEach(c => { if(!c) return; const ds = firstVisibleDatasetIndex(c); const active = ds === null ? [] : [{datasetIndex: ds, index: index}]; c.setActiveElements(active); if(c.tooltip) c.tooltip.setActiveElements(active, {x: c.scales.x.getPixelForValue(index), y: (c.chartArea.top + c.chartArea.bottom) / 2}); c.update('none'); }); }
function clearSyncCursor() { syncCursorState.index = null; charts.forEach(c => { if(!c) return; c.setActiveElements([]); if(c.tooltip) c.tooltip.setActiveElements([], {x: 0, y: 0}); c.update('none'); }); }
function attachSyncCursor() { charts.forEach(c => { if(!c || !c.canvas) return; c.canvas.addEventListener('mousemove', evt => { const points = c.getElementsAtEventForMode(evt, 'index', {intersect:false}, false); if(points && points.length) syncCursorToIndex(points[0].index); }); c.canvas.addEventListener('mouseleave', clearSyncCursor); }); }
const baseOpts = { responsive:true, maintainAspectRatio:false, interaction:{mode:'index',intersect:false}, plugins:{legend:{display:false}}, scales:{ x:{type:'category', ticks:{color:'#888',font:{size:10},maxRotation:0,autoSkip:true,maxTicksLimit:14}, grid:{color:'#2a2d35'}}, y:{ticks:{color:'#888'}, grid:{color:'#2a2d35'}} } };
const commitThreshDS = () => T.commit_pct.map(t => ({label:t.label, data:D.labels.map(_=>t.y), borderColor:t.color, borderWidth:1.2, borderDash:[8,4], pointRadius:0, fill:false, tension:0}));
const charts=[];
new Chart(document.getElementById('c1'), { type:'line', data:{ labels:D.labels, datasets:[ {label:'RAM used%', data:D.used_pct, borderColor:'#5fafff', backgroundColor:'rgba(95,175,255,0.1)', borderWidth:1.5, pointRadius:0, fill:true}, {label:'commit%', data:D.commit_pct, borderColor:'#888', borderWidth:1, borderDash:[2,2], pointRadius:0}, ...commitThreshDS() ]}, options:{...baseOpts, scales:{...baseOpts.scales, y:{...baseOpts.scales.y, min:0, max:100}}}, plugins:[markerPlugin, syncCursorPlugin] }); charts.push(Chart.getChart('c1'));
new Chart(document.getElementById('c2'), { type:'line', data:{ labels:D.labels, datasets:[ {label:'Pagefile used (GB)', data:D.pagefile_gb, borderColor:'#feca57', borderWidth:1.5, pointRadius:0}, {label:'Memory compression (GB)', data:D.comp_gb, borderColor:'#ff9ff3', borderWidth:1.5, pointRadius:0} ]}, options:baseOpts, plugins:[markerPlugin, syncCursorPlugin] }); charts.push(Chart.getChart('c2'));
new Chart(document.getElementById('c3'), { type:'line', data:{ labels:D.labels, datasets:[ {label:'Hard faults/s', data:D.faults, borderColor:'#ff6b6b', backgroundColor:'rgba(255,107,107,0.1)', borderWidth:1, pointRadius:0, fill:true} ]}, options:{...baseOpts, scales:{...baseOpts.scales, y:{...baseOpts.scales.y, type:'logarithmic'}}}, plugins:[markerPlugin, syncCursorPlugin] }); charts.push(Chart.getChart('c3'));
new Chart(document.getElementById('c4'), { type:'line', data:{ labels:D.labels, datasets:[ {label:'KiCad (GB)', data:D.kicad_mb.map(v=>+(v/1024).toFixed(2)), borderColor:'#feca57', borderWidth:1.5, pointRadius:0}, {label:'vmmemWSL (GB)', data:D.vmmem_mb.map(v=>+(v/1024).toFixed(2)), borderColor:'#5fafff', borderWidth:1.5, pointRadius:0}, {label:'Chrome total (GB)', data:D.chrome_mb.map(v=>+(v/1024).toFixed(2)), borderColor:'#48dbfb', borderWidth:1.5, pointRadius:0}, {label:'OpenCode (GB)', data:D.opencode_mb.map(v=>+(v/1024).toFixed(2)), borderColor:'#ff9ff3', borderWidth:1.5, pointRadius:0} ]}, options:{...baseOpts, plugins:{...baseOpts.plugins, legend:{display:true, labels:{color:'#c0c0c0', font:{size:11}}}}}, plugins:[markerPlugin, syncCursorPlugin] }); charts.push(Chart.getChart('c4'));
document.getElementById('tgl-commit').addEventListener('change', e => { const c1=charts[0]; for(let i=2;i<c1.data.datasets.length;i++) c1.setDatasetVisibility(i, e.target.checked); c1.update(); });
attachSyncCursor();
window.addEventListener('resize', () => charts.forEach(c=>c&&c.resize()));
setTimeout(() => charts.forEach(c=>c&&c.resize()), 100);
</script>
</body>
</html>
'''


def render_html(csv_path: Path, output_path: Path, bucket_min: int, capacities: list[int]) -> dict[str, Any]:
    rows, columns = read_rows(csv_path)
    interval = median_interval_seconds(rows)
    data = bucketize(rows, bucket_min)
    summary = build_summary(rows, capacities, interval)
    markers = auto_markers(data, summary)
    thresholds = {"commit_pct": [
        {"y": 75, "color": "#48dbfb", "label": "Commit 75% 경고"},
        {"y": 100, "color": "#ff6b6b", "label": "Commit 100% 한계"},
    ]}
    st = csv_path.stat()
    meta = {
        "generator_name": GENERATOR_NAME,
        "generator_version": GENERATOR_VERSION,
        "chartjs_version": CHARTJS_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_csv": str(csv_path),
        "source_csv_name": csv_path.name,
        "source_size_bytes": st.st_size,
        "source_mtime_utc": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
        "source_sha256": sha256_file(csv_path),
        "schema_sha256": schema_hash(columns),
        "row_count": len(rows),
        "data_start": rows[0]["timestamp"],
        "data_end": rows[-1]["timestamp"],
        "bucket_min": bucket_min,
        "capacity_candidates_gb": capacities,
        "embedded_points": len(data["labels"]),
    }
    html = HTML_TEMPLATE.replace("__CHARTJS__", fetch_chartjs())
    html = html.replace("__META__", html_escape_json(meta))
    html = html.replace("__DATA__", html_escape_json(data))
    html = html.replace("__SUMMARY__", html_escape_json(summary))
    html = html.replace("__MARKERS__", html_escape_json(markers))
    html = html.replace("__THRESHOLDS__", html_escape_json(thresholds))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")
    return meta


def extract_meta(html_path: Path) -> dict[str, Any]:
    text = html_path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"window\.MEMLENS_DASHBOARD_META\s*=\s*(\{.*?\});", text, re.S)
    if not m:
        raise SystemExit(f"No MEMLENS_DASHBOARD_META found in {html_path}")
    return json.loads(m.group(1))


def verify_html(html_path: Path, csv_path: Path | None) -> int:
    meta = extract_meta(html_path)
    if csv_path is None:
        csv_path = Path(meta.get("source_csv", ""))
    csv_path = csv_path.expanduser()
    problems = []
    if not csv_path.exists():
        problems.append(f"source CSV missing: {csv_path}")
    else:
        st = csv_path.stat()
        cur_sha = sha256_file(csv_path)
        if meta.get("source_sha256") != cur_sha:
            problems.append("source_sha256 mismatch")
        if int(meta.get("source_size_bytes", -1)) != st.st_size:
            problems.append("source_size_bytes mismatch")
        if meta.get("generator_version") != GENERATOR_VERSION:
            problems.append(f"generator_version mismatch: html={meta.get('generator_version')} script={GENERATOR_VERSION}")
    print(json.dumps({"html": str(html_path), "csv": str(csv_path), "ok": not problems, "problems": problems, "meta": meta}, ensure_ascii=False, indent=2))
    return 1 if problems else 0


def parse_capacities(s: str) -> list[int]:
    vals = [int(x.strip()) for x in s.split(",") if x.strip()]
    if not vals:
        raise argparse.ArgumentTypeError("capacity list is empty")
    return vals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate/update MemLens dashboard HTML")
    parser.add_argument("input_csv", nargs="?", help="MemLens CSV path. If omitted, latest memlens-*.csv in script directory is used.")
    parser.add_argument("-o", "--output", default=str(default_output()), help="Output HTML path")
    parser.add_argument("--latest", action="store_true", help="Use latest memlens-*.csv in --search-dir or script directory")
    parser.add_argument("--search-dir", default=None, help="Directory to search for latest memlens-*.csv")
    parser.add_argument("--bucket-min", type=int, default=5, help="Downsample bucket minutes")
    parser.add_argument("--capacities", type=parse_capacities, default=DEFAULT_CAPACITIES, help="Comma-separated RAM candidates, e.g. 32,48,64,96,128")
    parser.add_argument("--verify", metavar="HTML", help="Verify an existing HTML against its embedded source CSV metadata")
    parser.add_argument("--open", action="store_true", help="Open output with explorer.exe after generation (WSL/Windows)")
    parser.add_argument("--version", action="version", version=f"{GENERATOR_NAME} {GENERATOR_VERSION}")
    args = parser.parse_args(argv)

    if args.verify:
        csv_path = Path(args.input_csv).expanduser() if args.input_csv else None
        return verify_html(Path(args.verify).expanduser(), csv_path)

    script_dir = Path(__file__).resolve().parent
    search_dir = Path(args.search_dir).expanduser() if args.search_dir else script_dir
    if args.input_csv and not args.latest:
        csv_path = Path(args.input_csv).expanduser()
    else:
        csv_path = find_latest_csv(search_dir)
    if not csv_path.exists():
        raise SystemExit(f"CSV not found: {csv_path}")
    output_path = Path(args.output).expanduser()
    meta = render_html(csv_path.resolve(), output_path, args.bucket_min, args.capacities)
    print(f"WROTE {output_path}")
    print(f"SOURCE {csv_path.resolve()}")
    print(f"ROWS {meta['row_count']} POINTS {meta['embedded_points']} SHA256 {meta['source_sha256'][:16]}... VERSION {GENERATOR_VERSION}")
    if args.open:
        os.system(f"explorer.exe {str(output_path)} >/dev/null 2>&1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
