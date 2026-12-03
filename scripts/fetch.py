#!/usr/bin/env python3
"""model-radar M1 —— 数据管道验证脚本。

只做一件事：拉 OpenRouter + HF 镜像，合并去重，打印近期新模型。
不写数据库、不起服务、不改系统。产物落在 data/ 下。

用法:
    python fetch.py                 # 默认 21 天
    python fetch.py --days 7
    python fetch.py --json          # 只输出 JSON
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

OR_URL = "https://openrouter.ai/api/v1/models"
HF_URL = "https://hf-mirror.com/api/models"

# A 类白名单机构：只收通用对话/推理旗舰权重
HF_ORGS = [
    "deepseek-ai", "Qwen", "zai-org", "moonshotai", "openai", "google",
    "meta-llama", "mistralai", "microsoft", "amazon-fmr", "thinkingmachines",
    "MiniMaxAI", "stepfun-ai", "tencent", "XiaomiMiMo", "inclusionAI", "ai-sage",
]

# 这些 tag 说明仓库是别人的衍生品，不是原创发布
DERIVED_TAGS = ("base_model:finetune", "base_model:quantized", "base_model:adapter",
                "base_model:merge", "base_model:quantized:")

# tag 漏标很常见（如 xxx-Yyy-GGUF 不带 base_model 标签），用命名兜底
DERIVED_SUFFIX = (
    "-gguf", "-fp8", "-fp4", "-mxfp4", "-nf4", "-awq", "-gptq", "-int4", "-int8",
    "-q4_k_m", "-q8_0", "-exl2", "-mlx", "-onnx", "-base", "-preview",
    "-singprobe", "-research", "-abliterated", "-uncensored", "-heretic",
)

# OpenRouter 的同一模型会有 :free / :batch / :extended 变体和 ~xxx-latest 别名
VARIANT_SUFFIX = (":free", ":batch", ":extended", ":thinking", ":online")

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def get_json(url: str, timeout: int = 30, retries: int = 3) -> dict | list:
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "model-radar/0.1 (+local)",
                "Accept": "application/json",
            })
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"fetch failed: {url} ({last})")


def is_variant(model_id: str) -> bool:
    if model_id.startswith("~"):
        return True
    # OpenRouter 自家的路由伪模型，不是真模型
    if model_id.startswith("openrouter/") or "/auto" in model_id:
        return True
    return any(model_id.endswith(s) for s in VARIANT_SUFFIX)


def is_derived(tags: list[str], model_id: str = "", library: str | None = None) -> bool:
    if library in ("gguf", "mlx", "onnx", "peft"):
        return True
    if any(t.startswith(DERIVED_TAGS) for t in tags):
        return True
    low = model_id.lower()
    return any(low.endswith(s) for s in DERIVED_SUFFIX)


def fmt_price(v: str | None) -> str:
    try:
        p = float(v or 0)
    except (TypeError, ValueError):
        return "-"
    if p < 0:
        return "n/a"
    if p == 0:
        return "free"
    per_m = p * 1_000_000
    return f"${per_m:.2f}" if per_m >= 0.1 else f"${per_m:.3f}"


def fmt_ctx(n: int | None) -> str:
    if not n:
        return "-"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    return f"{n // 1000}K"


def fmt_size(n: int | None) -> str:
    if not n:
        return "-"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}TB?" if False else f"{n / 1_000_000:.1f}M"
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(n)


def pull_openrouter(cutoff_ts: float) -> list[dict]:
    raw = get_json(OR_URL)
    items = raw.get("data", []) if isinstance(raw, dict) else []
    out = []
    for m in items:
        mid = m.get("id", "")
        if is_variant(mid):
            continue
        created = m.get("created") or 0
        if created < cutoff_ts:
            continue
        aa = (m.get("benchmarks") or {}).get("artificial_analysis") or {}
        arena = (m.get("benchmarks") or {}).get("design_arena") or []
        elo = None
        rank = None
        if arena:
            best = max(arena, key=lambda a: a.get("elo") or 0)
            elo, rank = best.get("elo"), best.get("rank")
        arch = m.get("architecture") or {}
        price = m.get("pricing") or {}
        out.append({
            "source": "openrouter",
            "id": mid,
            "name": m.get("name") or mid,
            "vendor": mid.split("/")[0],
            "released": datetime.fromtimestamp(created, timezone.utc).strftime("%Y-%m-%d"),
            "released_ts": created,
            "ctx": m.get("context_length"),
            "price_in": price.get("prompt"),
            "price_out": price.get("completion"),
            "modality": arch.get("modality"),
            "hf_id": m.get("hugging_face_id"),
            "aa_index": aa.get("intelligence_index"),
            "arena_elo": elo,
            "arena_rank": rank,
            "desc": (m.get("description") or "").strip().replace("\n", " "),
        })
    return out


def _pull_org(org: str, cutoff_iso: str, min_likes: int) -> list[dict]:
    q = urllib.parse.urlencode({
        "author": org, "sort": "createdAt", "direction": -1, "limit": 40,
    })
    rows = get_json(f"{HF_URL}?{q}", timeout=45)
    if not isinstance(rows, list):
        return []
    out = []
    for r in rows:
            created = r.get("createdAt") or ""
            if created < cutoff_iso:
                continue
            tags = r.get("tags") or []
            rid = r.get("id") or ""
            if is_derived(tags, rid, r.get("library_name")):
                continue
            ptag = r.get("pipeline_tag")
            if ptag not in ("text-generation", "image-text-to-text", None):
                continue
            # 信号太弱的仓库（研究用/实验性）不值得进时间线
            if (r.get("likes") or 0) < min_likes:
                continue
            lic = next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), "?")
            out.append({
                "source": "hf",
                "id": r.get("id"),
                "name": r.get("id"),
                "vendor": org,
                "released": created[:10],
                "released_ts": datetime.fromisoformat(
                    created.replace("Z", "+00:00")).timestamp(),
                "ctx": None,
                "price_in": None,
                "price_out": None,
                "modality": ptag,
                "hf_id": r.get("id"),
                "aa_index": None,
                "arena_elo": None,
                "arena_rank": None,
                "downloads": r.get("downloads"),
                "likes": r.get("likes"),
                "license": lic,
                "desc": "",
            })
    return out


def pull_hf(cutoff_iso: str, min_likes: int = 30, quiet: bool = False) -> list[dict]:
    """并发拉取白名单机构，单机构失败不影响整体。"""
    out: list[dict] = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(_pull_org, org, cutoff_iso, min_likes): org for org in HF_ORGS}
        for fut in as_completed(futs):
            org = futs[fut]
            try:
                out.extend(fut.result())
            except Exception as e:  # noqa: BLE001
                if not quiet:
                    print(f"  ! {org}: {e}", file=sys.stderr)
    return out


def merge(or_items: list[dict], hf_items: list[dict]) -> list[dict]:
    by_hf = {h["hf_id"]: h for h in hf_items if h.get("hf_id")}
    used = set()
    merged = []
    for m in or_items:
        m = dict(m)
        hid = m.get("hf_id")
        if hid and hid in by_hf:
            h = by_hf[hid]
            m["source"] = "openrouter+hf"
            m["downloads"] = h.get("downloads")
            m["likes"] = h.get("likes")
            m["license"] = h.get("license")
            used.add(hid)
        merged.append(m)
    for h in hf_items:
        if h["hf_id"] not in used:
            merged.append(h)
    merged.sort(key=lambda x: x["released_ts"], reverse=True)
    return merged


def render(rows: list[dict], days: int) -> str:
    lines = []
    lines.append(f"== 近 {days} 天新模型 / 新权重  ({len(rows)} 条) ==")
    lines.append("")
    hdr = f"{'日期':<10} {'来源':<14} {'模型':<46} {'上下文':>7} {'价格/M':>14} {'AA':>4} {'Elo':>5}"
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for r in rows:
        src = {"openrouter": "API", "hf": "HF权重", "openrouter+hf": "API+权重"}[r["source"]]
        price = "-"
        if r["price_in"] is not None:
            price = f"{fmt_price(r['price_in'])}/{fmt_price(r['price_out'])}"
        name = r["name"]
        if len(name) > 44:
            name = name[:43] + "…"
        lines.append(
            f"{r['released']:<10} {src:<14} {name:<46} "
            f"{fmt_ctx(r['ctx']):>7} {price:>14} "
            f"{(r['aa_index'] if r['aa_index'] is not None else '-'):>4} "
            f"{(r['arena_elo'] if r['arena_elo'] else '-'):>5}"
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=21)
    ap.add_argument("--min-likes", type=int, default=30)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=args.days)
    cutoff_ts = cutoff.timestamp()
    cutoff_iso = cutoff.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    print(f"[1/3] OpenRouter …", file=sys.stderr)
    or_items = pull_openrouter(cutoff_ts)
    print(f"      {len(or_items)} 条", file=sys.stderr)

    print(f"[2/3] HF 镜像（{len(HF_ORGS)} 个机构）…", file=sys.stderr)
    hf_items = pull_hf(cutoff_iso, min_likes=args.min_likes)
    print(f"      {len(hf_items)} 条（已排除量化/微调/LoRA 衍生与低热度仓库）", file=sys.stderr)

    print(f"[3/3] 合并去重 …", file=sys.stderr)
    rows = merge(or_items, hf_items)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%d-%H%M%S")
    payload = {"generated_at": now.isoformat(), "days": args.days, "models": rows}
    (DATA_DIR / f"snapshot-{stamp}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA_DIR / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print()
        print(render(rows, args.days))
        print()
        print(f"快照已写入: {DATA_DIR / 'latest.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
