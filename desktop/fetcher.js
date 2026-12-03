"use strict";
/**
 * 数据管道（fetch.py 的 JS 移植版）——打包后的应用不再依赖本机 Python。
 * 逻辑与 scripts/fetch.py 一一对应；两边如有改动需同步。
 */

const OR_URL = "https://openrouter.ai/api/v1/models";
const HF_URL = "https://hf-mirror.com/api/models";
const UA = "model-radar/1.0 (+local)";

/* A 类白名单机构：只收通用对话/推理旗舰权重 */
const HF_ORGS = [
  "deepseek-ai", "Qwen", "zai-org", "moonshotai", "openai", "google",
  "meta-llama", "mistralai", "microsoft", "amazon-fmr", "thinkingmachines",
  "MiniMaxAI", "stepfun-ai", "tencent", "XiaomiMiMo", "inclusionAI", "ai-sage",
];

const DERIVED_TAGS = [
  "base_model:finetune", "base_model:quantized", "base_model:adapter",
  "base_model:merge", "base_model:quantized:",
];

/* tag 漏标很常见，用命名兜底 */
const DERIVED_SUFFIX = [
  "-gguf", "-fp8", "-fp4", "-mxfp4", "-nf4", "-awq", "-gptq", "-int4", "-int8",
  "-q4_k_m", "-q8_0", "-exl2", "-mlx", "-onnx", "-base", "-preview",
  "-singprobe", "-research", "-abliterated", "-uncensored", "-heretic",
];

const VARIANT_SUFFIX = [":free", ":batch", ":extended", ":thinking", ":online"];

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function getJson(url, { timeout = 30000, retries = 3 } = {}) {
  let last = null;
  for (let i = 0; i < retries; i++) {
    const ac = new AbortController();
    const timer = setTimeout(() => ac.abort(), timeout);
    try {
      const res = await fetch(url, {
        headers: { "User-Agent": UA, Accept: "application/json" },
        signal: ac.signal,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return await res.json();
    } catch (err) {
      last = err;
      await sleep(1500 * (i + 1));
    } finally {
      clearTimeout(timer);
    }
  }
  throw new Error(`fetch failed: ${url} (${last && last.message})`);
}

function isVariant(id) {
  if (id.startsWith("~")) return true;
  if (id.startsWith("openrouter/") || id.includes("/auto")) return true;
  return VARIANT_SUFFIX.some(s => id.endsWith(s));
}

function isDerived(tags, id = "", library = null) {
  if (["gguf", "mlx", "onnx", "peft"].includes(library)) return true;
  if ((tags || []).some(t => DERIVED_TAGS.some(d => t.startsWith(d)))) return true;
  const low = (id || "").toLowerCase();
  return DERIVED_SUFFIX.some(s => low.endsWith(s));
}

const ymd = ts => new Date(ts * 1000).toISOString().slice(0, 10);

async function pullOpenRouter(cutoffTs) {
  const raw = await getJson(OR_URL);
  const items = Array.isArray(raw && raw.data) ? raw.data : [];
  const out = [];
  for (const m of items) {
    const mid = m.id || "";
    if (isVariant(mid)) continue;
    const created = m.created || 0;
    if (created < cutoffTs) continue;

    const bench = m.benchmarks || {};
    const aa = bench.artificial_analysis || {};
    const arena = Array.isArray(bench.design_arena) ? bench.design_arena : [];
    let elo = null, rank = null;
    if (arena.length) {
      const best = arena.reduce((a, b) => ((b.elo || 0) > (a.elo || 0) ? b : a), arena[0]);
      elo = best.elo ?? null;
      rank = best.rank ?? null;
    }
    const arch = m.architecture || {};
    const price = m.pricing || {};
    out.push({
      source: "openrouter",
      id: mid,
      name: m.name || mid,
      vendor: mid.split("/")[0],
      released: ymd(created),
      released_ts: created,
      ctx: m.context_length ?? null,
      price_in: price.prompt ?? null,
      price_out: price.completion ?? null,
      modality: arch.modality ?? null,
      hf_id: m.hugging_face_id || null,
      aa_index: aa.intelligence_index ?? null,
      arena_elo: elo,
      arena_rank: rank,
      desc: String(m.description || "").trim().replace(/\\n/g, " "),
    });
  }
  return out;
}

async function pullOrg(org, cutoffMs, minLikes) {
  const q = new URLSearchParams({
    author: org, sort: "createdAt", direction: "-1", limit: "40",
  });
  const rows = await getJson(`${HF_URL}?${q}`, { timeout: 45000 });
  if (!Array.isArray(rows)) return [];
  const out = [];
  for (const r of rows) {
    const created = r.createdAt || "";
    if (!created) continue;
    const ms = Date.parse(created);
    if (!Number.isFinite(ms) || ms < cutoffMs) continue;

    const tags = r.tags || [];
    const rid = r.id || "";
    if (isDerived(tags, rid, r.library_name)) continue;

    const ptag = r.pipeline_tag;
    if (!["text-generation", "image-text-to-text", null, undefined].includes(ptag)) continue;
    if ((r.likes || 0) < minLikes) continue;

    const licTag = tags.find(t => t.startsWith("license:"));
    out.push({
      source: "hf",
      id: rid,
      name: rid,
      vendor: org,
      released: created.slice(0, 10),
      released_ts: Math.floor(ms / 1000),
      ctx: null,
      price_in: null,
      price_out: null,
      modality: ptag ?? null,
      hf_id: rid,
      aa_index: null,
      arena_elo: null,
      arena_rank: null,
      downloads: r.downloads ?? null,
      likes: r.likes ?? null,
      license: licTag ? licTag.split(":")[1] : "?",
      desc: "",
    });
  }
  return out;
}

/* 6 路并发，单机构失败不影响整体 */
async function pullHf(cutoffMs, minLikes = 30, onWarn = () => {}) {
  const out = [];
  const queue = HF_ORGS.slice();
  const workers = Array.from({ length: 6 }, async () => {
    while (queue.length) {
      const org = queue.shift();
      try {
        out.push(...await pullOrg(org, cutoffMs, minLikes));
      } catch (err) {
        onWarn(org, err);
      }
    }
  });
  await Promise.all(workers);
  return out;
}

function merge(orItems, hfItems) {
  const byHf = new Map();
  for (const h of hfItems) if (h.hf_id) byHf.set(h.hf_id, h);

  const used = new Set();
  const merged = [];
  for (const m of orItems) {
    const copy = { ...m };
    const hid = copy.hf_id;
    if (hid && byHf.has(hid)) {
      const h = byHf.get(hid);
      copy.source = "openrouter+hf";
      copy.downloads = h.downloads ?? null;
      copy.likes = h.likes ?? null;
      copy.license = h.license ?? null;
      used.add(hid);
    }
    merged.push(copy);
  }
  for (const h of hfItems) if (!used.has(h.hf_id)) merged.push(h);

  merged.sort((a, b) => b.released_ts - a.released_ts);
  return merged;
}

/**
 * 拉一次，覆盖最近 days 天。
 * @returns {{generated_at:string, days:number, models:object[]}}
 */
async function fetchAll({ days = 400, minLikes = 30, onWarn } = {}) {
  const cutoffTs = Math.floor(Date.now() / 1000) - days * 86400;
  const cutoffMs = Date.now() - days * 86400 * 1000;

  const orItems = await pullOpenRouter(cutoffTs);
  const hfItems = await pullHf(cutoffMs, minLikes, onWarn);

  return {
    generated_at: new Date().toISOString(),
    days,
    models: merge(orItems, hfItems),
  };
}

module.exports = { fetchAll, HF_ORGS };
