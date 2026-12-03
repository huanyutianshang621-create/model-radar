# 模型雷达 · Model Radar

打开就能看到各家最近发布的模型：能力分、盲测 Elo、价格、是否开放权重，以及任选两个模型逐项对比。

![面板截图](docs/panel.png)

## 它解决什么

新模型发得太快，散落在各家的博客、评测榜、HuggingFace 里。这个面板把它们汇到一屏，按时间排好，标出哪些是新的，并且能用同一套口径横向比 —— 不比"谁最强"，比"最近这批里谁的能力/价格更合适"。

- **四档时段**：近 30 天 / 3 个月 / 半年 / 一年，纯前端切换，不联网
- **三根横条**：能力（Artificial Analysis 综合分）、盲测（LMArena Elo）、划算（能力分 ÷ 每百万 token 综合价）
- **NEW 标记**：比上次查看更新的、且落在 30 天内的条目
- **两模型对比**：12 项指标逐行对照，该高的标绿
- **点卡片开主页**：有 API 的跳 OpenRouter，只有权重的跳 HF 镜像

## 数据来源

| 来源 | 拿什么 |
|---|---|
| `openrouter.ai/api/v1/models` | 发布时间、上下文长度、模态、价格，以及**自带的** `benchmarks.artificial_analysis`（综合分与分维度）和 `benchmarks.design_arena`（Elo / 排名 / 胜率） |
| `hf-mirror.com/api/models` | 白名单机构的开放权重模型：下载量、点赞、许可证、发布时间 |

选这两个源的原因是它们都无需 API Key、无需抓取评测站页面，字段直接可用。HF 走 `hf-mirror.com` 是因为国内直连 `huggingface.co` 不稳定，两者是同一套 API。

### 白名单机构（18 家）

deepseek-ai, Qwen, zai-org, moonshotai, openai, google, meta-llama, mistralai, microsoft, amazon-fmr, thinkingmachines, MiniMaxAI, stepfun-ai, tencent, XiaomiMiMo, inclusionAI, ai-sage, baidu

### 过滤规则

HF 的 tag 标注不可信（例如量化版仓库常常不带 `base_model:quantized` 标签），所以用三层：

1. **tag 层**：`base_model:finetune|quantized|adapter|merge` 一律丢弃
2. **命名层**：后缀命中 `-gguf -fp8 -fp4 -mxfp4 -nf4 -awq -gptq -int4 -int8 -q4_k_m -q8_0 -exl2 -mlx -onnx -base -preview -singprobe -research -abliterated -uncensored -heretic` 丢弃（防止漏标的衍生仓库）
3. **热度层**：`likes < 30` 丢弃，或 `library_name` 属于 `gguf / mlx / onnx / peft`

OpenRouter 侧丢弃路由别名（`~xxx-latest`）、`-free/-batch/-extended/-thinking/-online` 变体、以及 `openrouter/` 开头的伪模型。

## 用法

### 桌面版（推荐）

从 [Releases](../../releases) 下载 `ModelRadar-*-portable.exe`，双击即用，无需安装、无需 Python。

- `Ctrl+Alt+M` 全局唤出/收起（被占用时自动改用 `Ctrl+Alt+R`、`Ctrl+Shift+M`、`Ctrl+Alt+N`）
- 关窗口收进托盘；托盘右键退出
- 首次运行带一份内置快照，界面不会白屏

> exe 未做代码签名，首次运行 SmartScreen 会提示"未知发布者"，选「更多信息 → 仍要运行」。

### 源码运行

只需要 Python 3.10+ 标准库，没有第三方依赖。

```bash
# 1. 拉数据 + 生成静态面板（离线可打开）
python scripts/fetch.py --days 400
python scripts/build_panel.py
# 产物：data/radar.html

# 2. 想要面板里的「刷新」按钮，起本地服务
python scripts/serve.py --open
```

Windows 上也直接双击 `启动面板.bat`（起服务并打开浏览器）。

`serve.py` 只监听 `127.0.0.1`，默认端口 8899，被占用自动顺延。它提供 `GET /`、`GET /api/data`、`POST /api/refresh` 三个端点 —— 静态文件页面无法跨域请求数据，所以刷新按钮必须有个本地服务兜底。

### 自己打包桌面版

```bash
cd desktop
npm install
npm run build        # 产物输出到 ../../artifacts/
```

`desktop/` 里是 Electron 外壳：主进程起一个随机的本地端口服务，窗口加载它；数据管道是 `fetcher.js`（`scripts/fetch.py` 的 JS 移植，打包后运行时不依赖 Python）。

面板若改动，重新跑一次 `python scripts/build_panel.py` 会同步更新 `desktop/resources/` 里的模板和种子数据。

## 已知限制

- **新模型刚上架没有分数**：AA 综合分和 LMArena Elo 通常要 1–7 天才收录，这段时间显示 `—`，卡片会沉到列表底部
- **`created` 是 OpenRouter 上架时间**，比官方公告晚几小时到一天；要看准确发布日得回落到官方博客
- **「划算」不是"谁更强"**：它是每美元买到多少能力分，会偏爱便宜的小模型（实测 1.7B 的模型能拿 55 分/$，顶级模型只有 4 分/$）
- **横条刻度是相对的**：满格基准取当前所选时段内的最大值，所以同一个模型在 30 天视图和一年视图里条形长度不同
- **价格是 OpenRouter 的挂牌价**，与实际账单（缓存命中、批处理、阶梯价）可能有出入
- `amazon-fmr`、`ai-sage` 偶尔 503 或超时，单机构失败不影响整体

## 目录结构

```
scripts/
  fetch.py          双源拉取 → data/latest.json（含快照）
  build_panel.py    latest.json → data/radar.html（JSON 内联，离线可开）
  serve.py          本地服务：面板 + 刷新端点
desktop/
  main.js           Electron 主进程：窗口、托盘、全局快捷键、内嵌服务
  fetcher.js        数据管道（fetch.py 的 JS 移植）
  resources/        模板、内置快照、图标
docs/
  design.md         设计与边界（为什么这么设计、放弃过什么）
```

## 设计取舍

几个当初做的决定，写在 [docs/design.md](docs/design.md) 里：

- 不自建评测，只聚合公开分数（自建评测的成本和公信力都不划算）
- 不做常驻轮询，打开即拉（模型发布不是秒级事件，没必要后台常驻）
- 先做自包含 HTML，好用再套桌面壳（界面代码零改动复用）
