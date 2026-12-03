# 模型雷达（Model Radar）— 方案与实现记录

> 状态：M1 数据管道、M2a 面板、M2b 桌面版、M3 对比视图均已落地（2026-12-03）。桌面版为单文件绿色 exe（Electron 45 + 内置 JS 数据管道，运行时不依赖 Python）。
> 位置：`D:\DSH-Workspace\apps\model-radar\`

---

## 1. 目标与已确认的范围

一句话：**打开电脑时，一眼看到"这段时间哪些模型发布了 / 哪些变强了"，并能任选两个模型并排对比。**

已定死、不再讨论的边界：

| 项 | 决定 | 原因 |
|---|---|---|
| 实时性 | 打开即拉，不追求 10 分钟内知道 | 不需要常驻进程，架构简化一个量级 |
| 评测 | 不自建评测集 | 成本高，且 OpenRouter 已内嵌第三方分数 |
| 端 | 只要 Windows 桌面 | 不做移动端、不做响应式 |
| 通知 | 桌面 Toast（可选） | 不做邮件 / IM 推送 |
| 开源权重 | 只收 A 类白名单机构 | 避免被 HF 微调/量化衍生淹没 |
| 对比 | 任选两个模型主动比 | 不预设 baseline，DeepSeek V4.1 Flash 作为默认预选 |

---

## 2. 数据源：实测结论

### 2.1 主源 —— OpenRouter（`GET https://openrouter.ai/api/v1/models`）

一次请求拿到全量模型，公开、无需 key、实测约 3 秒。单条目包含：

- `created`（发布时间，unix 秒）、`name`、`id`
- `context_length`、`architecture.modality` / `input_modalities`
- `pricing`（按 token 计价，需 ×1e6 转成 $/M）
- `hugging_face_id`（**闭源与开源两套数据的连接键**）
- `benchmarks.artificial_analysis`：`intelligence_index` 及 engineering / legal / finance / cyber / healthcare 等分维度
- `benchmarks.design_arena`：LMArena Elo、rank、win_rate（按 3d / codecategories / dataviz / gamedev / uicomponent / website 等分类）

**这一条源就覆盖了"判断层"的全部需求**，原计划的无头抓取、页面 diff 全部取消。

### 2.2 补充源 —— HF 镜像（`GET https://hf-mirror.com/api/models`）

- `huggingface.co` 直连在本机 fetch 失败；`hf-mirror.com` 返回 200 且是同一套 API，**默认走镜像**，base URL 可切换。
- 查询参数：`author=<org>&sort=createdAt&direction=-1&limit=40`
- 需要的字段：`id`、`createdAt`、`tags`（含 `license:` 与 `base_model:*`）、`likes`、`downloads`、`library_name`、`pipeline_tag`

---

## 3. 已实现的过滤规则（M1 实测迭代出来的）

### 3.1 OpenRouter 侧

| 规则 | 说明 |
|---|---|
| 丢弃 `~xxx-latest` | 别名条目，指向另一个真模型 |
| 丢弃 `:free` `:batch` `:extended` `:thinking` `:online` 后缀 | 同一模型的接线变体 |
| 丢弃 `openrouter/` 开头、含 `/auto` 的 id | 路由伪模型（Auto Router / Auto Code），价格为 -1 |

### 3.2 HF 侧（三层过滤，缺一层就废）

之所以需要三层，是因为**HF 的 tag 标注经常漏标**。实测发现 `inclusionAI/ZwZ2-27B-Qwen3.8-GGUF` 这种明显是量化的仓库，tags 里并没有 `base_model:quantized`。

| 层 | 规则 |
|---|---|
| 1. tag | 含 `base_model:finetune` / `:quantized` / `:adapter` / `:merge` → 丢弃 |
| 2. 命名兜底 | id 以 `-gguf` `-fp8` `-fp4` `-mxfp4` `-awq` `-gptq` `-int4/8` `-mlx` `-onnx` `-base` `-research` `-abliterated` `-uncensored` 等结尾 → 丢弃 |
| 3. 信号强度 | `likes < 30` → 丢弃；`library_name ∈ {gguf, mlx, onnx, peft}` → 丢弃 |

机构白名单（18 家）：
`deepseek-ai, Qwen, zai-org, moonshotai, openai, google, meta-llama, mistralai, microsoft, amazon-fmr, thinkingmachines, MiniMaxAI, stepfun-ai, tencent, XiaomiMiMo, inclusionAI, ai-sage`

> 为什么必须要第 3 层：实测 `Inkling-2-Mini` 发布后，趋势榜前 30 里 7 个是它的衍生仓库（GGUF / GSQ 量化 / 去审查 / agent 适配 / 蒸馏 / 推文检测）。靠 tag 和命名能滤掉大部分，`likes` 阈值兜住剩下的。

---

## 4. 架构

```
启动 / 手动刷新
   ├─ GET openrouter  ─→ 全量 API 模型（含 AA / LMArena 分数）
   └─ GET hf-mirror   ─→ 18 个机构的原创权重（并发 6 路）
          ↓
     merge（用 hugging_face_id 做 JOIN：同一条目标记为 "API+权重"）
          ↓
     本地 data/latest.json + 历史快照
          ↓
     与"上次打开时间"比较 → 高亮增量
          ↓
     Tauri 单窗口：时间线 + 双模型对比 + 托盘角标
```

**没有常驻进程、没有定时任务、没有本地 HTTP 服务。** 启动拉一次，缓存秒开，点刷新再拉。

---

## 5. 数据模型（合并后的单条记录）

```jsonc
{
  "source": "openrouter | hf | openrouter+hf",
  "id": "openai/gpt-6.2-astra-20261117",
  "name": "OpenAI: GPT-6.2 Astra",
  "vendor": "openai",
  "released": "2026-11-17",
  "released_ts": 1763xxxxx,
  "ctx": 1050000,
  "price_in": "0.000001",
  "price_out": "0.000005",
  "modality": "text+image+file->text",
  "hf_id": null,
  "aa_index": 62,
  "arena_elo": null,
  "arena_rank": null,
  "downloads": null,       // 仅 HF / 合并条目
  "likes": null,
  "license": null,
  "desc": "……"
}
```

---

## 6. 对比视图规格

任选 A、B 两个模型，逐行并排。缺数据一律显示 `—`，**不推算、不写总结、不调用 LLM 生成结论**。

| 行 | 来源字段 |
|---|---|
| 发布时间 | `released` |
| 厂商 | `vendor` |
| 是否开放权重 | `hf_id` 是否为空 / `source` |
| 输入价格（$/M） | `price_in × 1e6` |
| 输出价格（$/M） | `price_out × 1e6` |
| 上下文长度 | `ctx` |
| 输入模态 | `modality` |
| AA 综合指数 | `aa_index` |
| AA 分维度（工程/法务/金融/医疗/网络安全…） | `benchmarks.artificial_analysis.*` |
| LMArena Elo / 排名 | `arena_elo` / `arena_rank` |
| HF 下载量 / likes | `downloads` / `likes` |
| 许可证 | `license` |

---

## 7. 里程碑

| 阶段 | 内容 | 状态 |
|---|---|---|
| **M1** | 数据管道脚本：双源拉取、合并去重、控制台表格 | ✅ 已完成 |
| **M2a** | 自包含 HTML 面板：方块网格 + 增量高亮 + 时段切换（30天/3个月/半年/一年） | ✅ 已完成（2026-12-03） |
| **M2c** | 本地刷新服务 `serve.py` + 刷新按钮（拉满 400 天窗口，前端切时段不联网） | ✅ 已完成（2026-12-03） |
| **M2b** | 桌面单窗口：Electron 45 便携版，内置 HTTP 服务 + JS 数据管道，全局快捷键 Ctrl+Alt+M 唤起，托盘驻留，记住窗口尺寸 | ✅ 已完成（2026-12-03），改 Tauri 为 Electron 因本机无 Rust 工具链且 C 盘余量不足 |
| **M3** | 双模型对比视图 | ✅ 已随面板实现，待验收 |
| **M4** | 官方博客链接、Toast、开机自启 | 可选 |

当前产物：

- `scripts/fetch.py`：单文件、仅用标准库、无第三方依赖
- `scripts/build_panel.py`：把 `latest.json` 内联进单个 HTML，无外部依赖、可离线打开
- `data/radar.html`：生成的面板（自包含，约 27 KB）
- `更新并打开.bat`：双击 = 拉取 → 生成 → 打开
- `data/latest.json` + `data/snapshot-<时间戳>.json`：快照，供增量高亮

> 技术栈决定：先做自包含 HTML（零安装、当场能看），验收后再套 Tauri 2 壳，界面代码原样复用。放弃 PWA 方案——需要装浏览器快捷方式且同样没有全局快捷键。

---

## 8. 已知限制与坑（实测）

1. **第三方分数覆盖不全。** 新模型刚上架时 `aa_index` / `arena_elo` 常为 `null`，需要 1–7 天才有分。对比视图必须优雅处理空值。
2. **`amazon-fmr`、`ai-sage` 间歇性 503 / 读超时。** 已做 3 次重试 + 单机构失败不影响整体，但这两个机构的数据可能缺。
3. **中文控制台乱码。** Windows 管道下 Python 默认 GBK 输出，运行时需 `PYTHONIOENCODING=utf-8 PYTHONUTF8=1`。
4. **HF tag 不可信。** 任何只靠 `base_model:*` 过滤的方案都会漏掉大量量化仓库，命名兜底 + likes 阈值不是可选项。
5. **OpenRouter 的 `created` 不等于官方发布日期。** 它反映"上架时间"，通常比厂商公告晚几小时到一天。要精确日期需回落到官方博客，属于 M4 范围。
6. **首次拉取约 20–60 秒**（17 个机构并发 6 路）。M2 需要做"先出缓存、后台刷新"。
7. **一年窗口 273 条、页面 166 KB**：数据全量内联，切时段纯前端过滤，不产生网络请求；代价是每次刷新都重算整份 JSON。

---

## 9. 待定

- 是否保留 M4 的开机自启
- M2b 包 Tauri 壳的时机：先自用一周还是面板够用就不再包
