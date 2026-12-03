#!/usr/bin/env python3
"""把 data/latest.json 渲染成一个自包含的 HTML 面板（无外部依赖、可离线双击打开）。

用法:
    python build_panel.py             # 读 data/latest.json → data/radar.html
    python build_panel.py --days 30   # 先跑 fetch 再渲染
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "latest.json"
OUT = ROOT / "data" / "radar.html"

TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>模型雷达</title>
<style>
  :root{
    --bg:#0d1117; --panel:#161b22; --panel2:#1c2330; --line:#262d3a;
    --fg:#e6edf3; --dim:#8b96a5; --accent:#5b9dff; --new:#3fb950; --pick:#d29922;
    --c-aa:#5b9dff; --c-elo:#a371f7; --c-val:#3fb950;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--fg);
       font:14px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
  header{position:sticky;top:0;z-index:10;background:rgba(13,17,23,.93);
         backdrop-filter:blur(8px);border-bottom:1px solid var(--line);
         padding:11px 20px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
  h1{font-size:15px;margin:0;font-weight:600;letter-spacing:.02em}
  .meta{color:var(--dim);font-size:12px}
  #status{font-size:12px;color:var(--dim)}
  #status.err{color:#f85149}
  #status.ok{color:var(--new)}
  .spacer{flex:1}
  button{background:var(--panel2);color:var(--fg);border:1px solid var(--line);
         border-radius:7px;padding:6px 12px;cursor:pointer;font-size:13px}
  button:hover:not(:disabled){border-color:var(--accent)}
  button:disabled{opacity:.45;cursor:not-allowed}
  button.on{background:var(--accent);border-color:var(--accent);color:#06203f;font-weight:600}
  button.ready{border-color:var(--pick);color:var(--pick)}
  main{max-width:1280px;margin:0 auto;padding:16px 20px 0}

  /* ---------- 方块网格 ---------- */
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(252px,1fr));gap:10px}
  .tile{background:var(--panel);border:1px solid var(--line);border-radius:9px;
        padding:10px 12px 9px;cursor:pointer;position:relative;
        display:flex;flex-direction:column;gap:8px;min-height:118px}
  .tile:hover{border-color:var(--accent);background:var(--panel2)}
  .tile.isnew{border-left:3px solid var(--new)}
  .tile.picked{border-color:var(--pick);box-shadow:0 0 0 1px var(--pick) inset}
  .r1{display:flex;align-items:baseline;gap:8px}
  .nm{font-weight:600;font-size:13.5px;flex:1;min-width:0;
      overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .px{font-size:12px;color:#7ee0a1;font-variant-numeric:tabular-nums;white-space:nowrap}
  .sub{color:var(--dim);font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

  .metrics{display:flex;gap:12px;margin-top:auto}
  .metrics > span{flex:1;min-width:0}
  .metrics b{display:block;font-size:14px;font-weight:600;font-variant-numeric:tabular-nums;
             line-height:1.2;color:var(--fg)}
  .metrics i{display:block;font-style:normal;font-size:10.5px;color:var(--dim)}
  .metrics .top b{color:var(--new)}
  .bar{height:3px;border-radius:2px;background:#222a36;margin-top:4px;overflow:hidden}
  .bar > div{height:100%;border-radius:2px;width:0}
  .m-aa .bar > div{background:var(--c-aa)}
  .m-elo .bar > div{background:var(--c-elo)}
  .m-val .bar > div{background:var(--c-val)}

  .foot{display:flex;align-items:center;gap:6px;margin-top:1px}
  .tag{font-size:10px;padding:0 5px;border-radius:4px;border:1px solid var(--line);
       color:var(--dim);white-space:nowrap;line-height:15px}
  .tag.hf{color:#a371f7;border-color:#5a3d8a}
  .tag.both{color:#58a6ff;border-color:#2d5c8f}
  .tag.new{color:var(--new);border-color:#1f6f3d;background:rgba(63,185,80,.1)}
  .gap{flex:1}
  .pick{width:15px;height:15px;border:1px solid var(--line);border-radius:3px;
        cursor:pointer;flex:none}
  .tile.picked .pick{background:var(--pick);border-color:var(--pick)}
  .open{color:var(--dim);font-size:13px;padding:0 2px}
  .tile:hover .open{color:var(--accent)}

  .split{grid-column:1/-1;display:flex;align-items:center;gap:10px;color:var(--dim);
         font-size:11px;margin:12px 0 0}
  .split::after{content:"";flex:1;height:1px;background:var(--line)}
  .empty{color:var(--dim);text-align:center;padding:60px 0;grid-column:1/-1}

  footer{max-width:1280px;margin:0 auto;padding:22px 20px 40px;
         color:var(--dim);font-size:11.5px;line-height:1.9}
  footer b{color:#a5b3c4;font-weight:600}
  footer .sw{display:inline-block;width:9px;height:3px;border-radius:2px;
             vertical-align:middle;margin-right:4px}

  /* ---------- 时段 ---------- */
  #ranges{display:flex;gap:2px;background:var(--panel2);border:1px solid var(--line);
          border-radius:7px;padding:2px;margin-right:2px}
  #ranges button{background:transparent;border:0;padding:5px 9px;font-size:12px;
                 color:var(--dim);border-radius:5px}
  #ranges button:hover{color:var(--fg)}
  #ranges button.on{background:var(--panel);color:var(--fg);box-shadow:0 1px 2px rgba(0,0,0,.4)}

  /* ---------- 对比 ---------- */
  #cmp{display:none;position:fixed;inset:0;background:rgba(5,8,12,.88);z-index:50;
       padding:5vh 20px;overflow:auto}
  #cmp.show{display:block}
  .box{max-width:940px;margin:0 auto;background:var(--panel);border:1px solid var(--line);
       border-radius:12px;padding:20px 22px}
  .box h2{margin:0 0 14px;font-size:15px}
  .pickers{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:16px}
  select{width:100%;background:var(--panel2);color:var(--fg);border:1px solid var(--line);
         border-radius:7px;padding:8px;font-size:13px}
  table{width:100%;border-collapse:collapse;font-size:13px}
  td,th{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
  th{color:var(--dim);font-weight:500;font-size:12px;width:190px}
  td{font-variant-numeric:tabular-nums}
  .win{color:var(--new);font-weight:600}
  .close{float:right;cursor:pointer;color:var(--dim);font-size:13px}
  .hint{color:var(--dim);font-size:11.5px;margin-top:14px;line-height:1.8}
  .hint code{color:#a5b3c4;background:var(--panel2);padding:1px 4px;border-radius:3px}
</style>
</head>
<body>
<header>
  <h1>模型雷达</h1>
  <span class="meta" id="meta"></span>
  <span id="status"></span>
  <span class="spacer"></span>
  <nav id="ranges">
    <button data-r="30" class="on">近30天</button>
    <button data-r="91">近3个月</button>
    <button data-r="183">近半年</button>
    <button data-r="366">近一年</button>
  </nav>
  <button id="btnRefresh" title="重新拉取最新模型数据">刷新</button>
  <button id="btnNew">只看新的</button>
  <button id="btnCmp">对比两个模型</button>
</header>
<main><div class="grid" id="list"></div></main>

<footer>
  <b>能力</b> 第三方评测综合分，0–100，越高越强<br>
  <b>盲测</b> LMArena 人类盲测胜负分，1500 以上属第一梯队<br>
  <b>划算</b> 每 1 美元综合价换到的能力分，数字越大越省钱<br>
  <span class="sw" style="background:var(--c-aa)"></span>
  <span class="sw" style="background:var(--c-elo)"></span>
  <span class="sw" style="background:var(--c-val)"></span>
  三根横条只在当前这批模型内部相互比较，不代表绝对水平。新模型刚上架时常缺分，等 1–7 天。
  点方块打开模型主页，右下角小方框选两个可对比。
</footer>

<div id="cmp">
  <div class="box">
    <span class="close" id="closeCmp">✕ 关闭</span>
    <h2>并排对比</h2>
    <div class="pickers">
      <select id="selA"></select>
      <select id="selB"></select>
    </div>
    <table id="tbl"></table>
    <div class="hint">
      <b>综合价</b> 按输入输出 <code>3:1</code> 折算，单位美元/百万 token。
      <b>划算</b> = 能力分 ÷ 综合价。它只回答"同样的钱买到多少能力"，
      不涉及速度与延迟——那两项没有公开数据，不编。
    </div>
  </div>
</div>

<script>
let DATA = __DATA__;
let MODELS = [];
const LS_KEY = "model-radar.last-viewed";
const stored = localStorage.getItem(LS_KEY);
const lastViewed = stored ? Number(stored) : 0;
const isFile = location.protocol === "file:";
let onlyNew = false;
let picked = [];

/* 时段：一次拉满一年，切换纯前端过滤，不联网 */
const RANGES = [{d:30,l:"近30天"},{d:91,l:"近3个月"},{d:183,l:"近半年"},{d:366,l:"近一年"}];
const RANGE_KEY = "model-radar.range";
const NOW = Math.floor(Date.now() / 1000);
let rangeDays = Number(localStorage.getItem(RANGE_KEY)) || 30;
function inRange(m, d){ return (m.released_ts || 0) >= NOW - d * 86400; }
function rangeLabel(d){ for(const r of RANGES){ if(r.d === d) return r.l; } return "近 " + d + " 天"; }

/* ---------- 派生指标 ---------- */
/* NEW = 上次查看之后发布、且确实在近 30 天内的（拉满一年时不会满屏 NEW） */
function isNew(m){ return m.released_ts > lastViewed && m.released_ts > NOW - 30 * 86400; }
function num(v){ return (v === null || v === undefined) ? null : Number(v); }

/* 综合价：3 份输入 + 1 份输出，单位 美元/百万 token */
function blendedPerM(m){
  const i = num(m.price_in), o = num(m.price_out);
  if(i === null && o === null) return null;
  const a = i === null ? o : i, b = o === null ? a : o;
  return (0.75*a + 0.25*b) * 1e6;
}
/* 划算：每 1 美元综合价对应的能力分 */
function value(m){
  const b = blendedPerM(m), aa = num(m.aa_index);
  if(b === null || b <= 0 || aa === null) return null;
  return aa / b;
}
function usdPerM(v){
  if(v === 0) return "免费";
  return "$" + (v >= 0.1 ? v.toFixed(2) : v.toFixed(3));
}
function money(v){
  if(v === null || v === undefined) return "—";
  const p = Number(v);
  if(!isFinite(p)) return "—";
  return usdPerM(p * 1e6);
}
function ctxf(n){
  if(!n) return "—";
  return n >= 1e6 ? (n/1e6).toFixed(2)+"M" : Math.round(n/1000)+"K";
}
function score(m){ return num(m.aa_index) === null ? "—" : m.aa_index; }
function elo(m){ return num(m.arena_elo) === null ? "—" : m.arena_elo; }
function valf(m){ const v = value(m); return v === null ? "—" : Math.round(v); }

/* ---------- 主页链接 ---------- */
function orUrl(m){ return m.id ? "https://openrouter.ai/" + m.id : null; }
function hfUrl(m){ return m.hf_id ? "https://hf-mirror.com/" + m.hf_id : null; }
function primaryUrl(m){ return orUrl(m) || hfUrl(m); }

/* ---------- 排序与刻度 ---------- */
function hasScore(m){ return num(m.aa_index) !== null || num(m.arena_elo) !== null; }
function ordered(rows){
  return rows.filter(hasScore).concat(rows.filter(m => !hasScore(m)));
}
function bump(p, v){
  if(v === null || !isFinite(v)) return;
  if(p[0] === null || v < p[0]) p[0] = v;
  if(p[1] === null || v > p[1]) p[1] = v;
}
/* 三根横条的刻度来自当前可见的这批模型 */
function ranges(rows){
  const r = {aa:[null,null], elo:[null,null], val:[null,null]};
  for(const m of rows){
    bump(r.aa, num(m.aa_index));
    bump(r.elo, num(m.arena_elo));
    bump(r.val, value(m));
  }
  return r;
}
function pct(p, v){
  if(v === null || p[0] === null || p[1] === null) return 0;
  if(p[1] === p[0]) return v === p[0] ? 100 : 0;
  return Math.max(4, Math.round((v - p[0]) / (p[1] - p[0]) * 100));
}

/* ---------- 渲染 ---------- */
function esc(s){
  return String(s == null ? "" : s).replace(/[&<>"']/g, c =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}
function shortName(m){
  const n = String(m.name || "");
  const i = n.indexOf(":");
  /* 只去掉行首的 "厂商: " 前缀；冒号出现在前半段且前缀里没有斜杠时才算前缀 */
  if(i > 0 && i < 32 && n.slice(0, i).indexOf("/") < 0) return n.slice(i + 1).trim();
  return n;
}
function metric(cls, label, raw, p){
  const on = raw === null ? "" : ' style="width:' + pct(p, raw) + '%"';
  const top = (raw !== null && p[1] !== null && raw === p[1]) ? ' class="top"' : "";
  const shown = raw === null ? "—" : (cls === "m-val" ? Math.round(raw) : raw);
  return '<span class="' + cls + '"><b' + top + '>' + shown + '</b><i>' + label + '</i>'
       + '<div class="bar"><div' + on + '></div></div></span>';
}

function render(){
  const inSpan = MODELS.filter(m => inRange(m, rangeDays));
  const base = onlyNew ? inSpan.filter(isNew) : inSpan;
  const shown = ordered(base);
  const splitAt = shown.filter(hasScore).length;

  document.getElementById("meta").textContent =
    rangeLabel(rangeDays) + " · " + inSpan.length + " 条" + (onlyNew ? " · 其中 " + base.length + " 条新" : "");

  if(!shown.length){
    document.getElementById("list").innerHTML =
      '<div class="empty">' + (onlyNew ? "这个时段没有新模型。点「只看新的」切回全部。" : "这个时段还没有模型。换成更长的时段看看。") + '</div>';
    return;
  }

  const r = ranges(shown);
  let html = "";
  for(let i = 0; i < shown.length; i++){
    const m = shown[i];
    if(splitAt > 0 && splitAt < shown.length && i === splitAt){
      html += '<div class="split">暂无评测分 · 还在等评测榜收录</div>';
    }
    const src = m.source === "openrouter+hf" ? '<span class="tag both">API+权重</span>'
             : m.source === "hf" ? '<span class="tag hf">仅权重</span>' : "";
    const nw = isNew(m) ? '<span class="tag new">NEW</span>' : "";
    const url = primaryUrl(m);
    const tip = [m.name, m.vendor, m.modality, m.desc].filter(Boolean).join(" · ");
    html += '<div class="tile' + (isNew(m) ? " isnew" : "") + (picked.includes(m.id) ? " picked" : "")
         + '" data-id="' + esc(m.id) + '" title="' + esc(tip) + '">'
      + '<div class="r1"><span class="nm">' + esc(shortName(m)) + '</span>'
      + '<span class="px">' + money(m.price_in) + '/' + money(m.price_out) + '</span></div>'
      + '<div class="sub">' + esc(String(m.released).slice(5)) + ' · ' + esc(m.vendor)
      + ' · ' + ctxf(m.ctx) + '</div>'
      + '<div class="metrics">'
      + metric("m-aa", "能力", num(m.aa_index), r.aa)
      + metric("m-elo", "盲测", num(m.arena_elo), r.elo)
      + metric("m-val", "划算", value(m), r.val)
      + '</div>'
      + '<div class="foot">' + src + nw
      + '<span class="gap"></span>'
      + '<span class="pick" data-pick="' + esc(m.id) + '" title="加入对比"></span>'
      + '<span class="open" title="' + (url ? "打开模型主页" : "无主页链接") + '">'
      + (url ? "↗" : "") + '</span>'
      + '</div></div>';
  }
  document.getElementById("list").innerHTML = html;
  syncCmpBtn();
}

function syncCmpBtn(){
  const btn = document.getElementById("btnCmp");
  if(picked.length === 2){
    btn.classList.add("ready");
    btn.textContent = "对比选中的 2 个";
  } else {
    btn.classList.remove("ready");
    btn.textContent = picked.length ? "对比（已选 " + picked.length + "/2）" : "对比两个模型";
  }
}

/* ---------- 交互 ---------- */
function togglePick(id){
  const i = picked.indexOf(id);
  if(i >= 0) picked.splice(i, 1);
  else {
    if(picked.length >= 2) picked.shift();
    picked.push(id);
  }
  render();
}

document.getElementById("list").addEventListener("click", e => {
  const pk = e.target.closest(".pick");
  if(pk){
    e.stopPropagation();
    togglePick(pk.dataset.pick);
    return;
  }
  const tile = e.target.closest(".tile");
  if(!tile) return;
  const m = MODELS.find(x => x.id === tile.dataset.id);
  const url = m && primaryUrl(m);
  if(url) window.open(url, "_blank", "noopener");
});

/* ---------- 刷新 ---------- */
function setStatus(text, kind){
  const el = document.getElementById("status");
  el.textContent = text || "";
  el.className = kind || "";
}

async function doRefresh(){
  const btn = document.getElementById("btnRefresh");
  if(isFile){
    setStatus("离线打开：刷新按钮不可用，请双击「启动面板.bat」", "err");
    return;
  }
  btn.disabled = true;
  btn.textContent = "刷新中…";
  setStatus("正在拉取并重建，约 20 秒 …");
  try{
    const res = await fetch("/api/refresh", {method: "POST"});
    const j = await res.json();
    if(!j.ok) throw new Error(j.error || "未知错误");
    boot(j.payload);
    setStatus("已更新 " + new Date().toLocaleTimeString("zh-CN", {hour12:false}), "ok");
  }catch(err){
    setStatus("刷新失败：" + err.message, "err");
  }finally{
    btn.disabled = false;
    btn.textContent = "刷新";
  }
}

/* ---------- 对比 ---------- */
const LABELS = [
  ["发布时间", "released", null],
  ["厂商", "vendor", null],
  ["是否开放权重", "_open", null],
  ["输入价格 /百万", "price_in", "low"],
  ["输出价格 /百万", "price_out", "low"],
  ["综合价 /百万 (3:1)", "_blend", "low"],
  ["划算 (能力分/$)", "_value", "high"],
  ["上下文", "ctx", "high"],
  ["输入模态", "modality", null],
  ["能力 (AA 综合分)", "aa_index", "high"],
  ["盲测 (LMArena Elo)", "arena_elo", "high"],
  ["HF 下载量", "downloads", "high"],
  ["HF 点赞", "likes", "high"],
  ["许可证", "license", null],
];

function raw(m, k){
  if(k === "_blend") return blendedPerM(m);
  if(k === "_value") return value(m);
  return num(m[k]);
}
function valText(m, k){
  if(k === "_open") return m.hf_id ? "是" : "否";
  if(k === "_blend"){ const v = blendedPerM(m); return v === null ? "—" : usdPerM(v); }
  if(k === "_value"){ const v = value(m); return v === null ? "—" : Math.round(v) + " 分/$"; }
  if(k === "price_in" || k === "price_out") return money(m[k]);
  if(k === "ctx") return ctxf(m.ctx);
  if(k === "modality") return m.modality || "—";
  const v = m[k];
  return (v === null || v === undefined || v === "") ? "—" : v;
}
function byId(id){ return MODELS.find(m => m.id === id); }

function renderCmp(){
  const a = byId(document.getElementById("selA").value);
  const b = byId(document.getElementById("selB").value);
  const tbl = document.getElementById("tbl");
  if(!a || !b){ tbl.innerHTML = ""; return; }

  let html = '<tr><th></th><th>' + esc(a.name) + '</th><th>' + esc(b.name) + '</th></tr>';
  for(const [label, key, dir] of LABELS){
    let ca = "", cb = "";
    if(dir){
      const na = raw(a, key), nb = raw(b, key);
      if(na !== null && nb !== null && isFinite(na) && isFinite(nb) && na !== nb){
        const aWins = dir === "high" ? na > nb : na < nb;
        if(aWins) ca = "win"; else cb = "win";
      }
    }
    html += '<tr><th>' + label + '</th><td class="' + ca + '">' + esc(valText(a, key))
          + '</td><td class="' + cb + '">' + esc(valText(b, key)) + '</td></tr>';
  }
  tbl.innerHTML = html;
}

function openCmp(){
  const sels = [document.getElementById("selA"), document.getElementById("selB")];
  const opts = MODELS.map(m =>
    '<option value="' + esc(m.id) + '">' + esc(m.name) + '</option>').join("");
  sels.forEach(s => { s.innerHTML = opts; });
  if(picked.length === 2){
    sels[0].value = picked[0];
    sels[1].value = picked[1];
  } else if(MODELS.length > 1){
    sels[1].selectedIndex = 1;
  }
  document.getElementById("cmp").classList.add("show");
  renderCmp();
}

/* ---------- 启动 ---------- */
function boot(payload){
  DATA = payload || {};
  MODELS = (DATA.models || []).slice().sort((a, b) => b.released_ts - a.released_ts);
  render();
}

function syncRange(){
  document.querySelectorAll("#ranges button").forEach(b => {
    b.classList.toggle("on", Number(b.dataset.r) === rangeDays);
  });
}
document.querySelectorAll("#ranges button").forEach(b => {
  b.onclick = () => {
    rangeDays = Number(b.dataset.r);
    localStorage.setItem(RANGE_KEY, String(rangeDays));
    syncRange();
    render();
  };
});
document.getElementById("btnRefresh").onclick = doRefresh;
document.getElementById("btnNew").onclick = e => {
  onlyNew = !onlyNew;
  e.target.classList.toggle("on", onlyNew);
  render();
};
document.getElementById("btnCmp").onclick = openCmp;
document.getElementById("closeCmp").onclick = () => {
  document.getElementById("cmp").classList.remove("show");
};
document.getElementById("selA").onchange = renderCmp;
document.getElementById("selB").onchange = renderCmp;

if(isFile){
  document.getElementById("btnRefresh").title = "离线打开，无法刷新。用「启动面板.bat」打开即可。";
}

syncRange();
boot(DATA);
localStorage.setItem(LS_KEY, String(Math.floor(Date.now() / 1000)));
</script>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=None, help="先重新拉取数据")
    args = ap.parse_args()

    if args.days is not None:
        cmd = [sys.executable, str(ROOT / "scripts" / "fetch.py"),
               "--days", str(args.days), "--json"]
        print("→ 拉取数据 …", file=sys.stderr)
        res = subprocess.run(cmd, capture_output=True, text=True,
                             encoding="utf-8",
                             env={**os.environ, "PYTHONIOENCODING": "utf-8",
                                  "PYTHONUTF8": "1"})
        if res.returncode != 0:
            print(res.stderr[-2000:], file=sys.stderr)
            print("拉取失败，改用已有快照继续渲染", file=sys.stderr)

    if not DATA.exists():
        print(f"找不到 {DATA}，先运行 fetch.py", file=sys.stderr)
        return 1

    payload = json.loads(DATA.read_text(encoding="utf-8"))
    payload["generated_at"] = datetime.now(timezone.utc).isoformat()

    html = TEMPLATE.replace("__DATA__", json.dumps(payload, ensure_ascii=False))
    OUT.write_text(html, encoding="utf-8")

    # 桌面版（Electron）复用同一套界面与数据：模板里保留 __DATA__ 占位
    res = ROOT / "desktop" / "resources"
    res.mkdir(parents=True, exist_ok=True)
    (res / "template.html").write_text(TEMPLATE, encoding="utf-8")
    (res / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"已生成: {OUT}  （{len(payload.get('models', []))} 条，{len(html)//1024} KB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
