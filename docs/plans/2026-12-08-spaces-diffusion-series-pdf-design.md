# 科学空间《生成扩散模型漫谈》系列批量导出 PDF — 设计文档

日期：2026-12-08
状态：已与用户对齐（路线 = Playwright 直接打开原页面；产物 = 单篇 PDF + 带书签合集）

## 目标

将苏剑林《科学空间》(spaces.ac.cn) 《生成扩散模型漫谈》全系列 31 篇批量导出为排版完好的
PDF（公式矢量渲染、无侧栏/评论/打赏/导航），单篇可单独翻阅，合集带可点击书签，供理论学习做笔记。

## 已验证的关键事实（2026-12-08 实测）

1. 系列共 31 篇：2022-06 的（一）archives/9119 → 2025-11 的（三十一）archives/11428，
   31 个 URL 已逐一验证全部返回 200。文章 ID 依次为：
   9119 9152 9164 9181 9209 9228 9245 9246 9257 9262 9271 9280 9305 9370 9379
   9467 9497 9509 9662 9668 9881 10047 10055 10077 10085 10567 10617 10633 10711 10958 11428
2. 反爬：JS Cookie 挑战。裸 requests 首次请求 403 + Set-Cookie + JS 自跳转，带 cookie 重试即 200；
   真实 Chromium 自动通过。→ requests 直连方案会 403（docs/plan.md 原方案的硬伤之一）。
3. 公式：正文为原始 LaTeX（`$...$` 行内 + `\begin{equation}` 块级），由站方自托管
   **MathJax 2.7.9**（`TeX-AMS-MML_HTMLorMML`，AMS 自动编号，内联配置在 `<head>`）客户端渲染。
   MathJax 2 无 `typesetPromise`（MathJax 3 API）→ docs/plan.md 的公式等待逻辑会静默失效（硬伤之二）。
   正确等待方式：`MathJax.Hub.Queue([...])` 末尾追加自定义回调（marker 模式）。
4. 主题 geekg 自带完整 `@media print` 样式：隐藏 `#SideBar #Header #PostComment #comments
   #similar #breadcrumb #pay #tools #entrynavigation #content_tips #Footer #MobileSideBar
   #MainMenu #MainMenuiPad #print #share #HeadUn`，正文全宽黑字 → `page.pdf()` 天然输出干净版面。
5. 正文容器 `#PostContent`（div id），标题 `.PostHead h1`；图片 `/usr/uploads/`；代码高亮 Prism。

## 方案（相对 docs/plan.md 的调整）

保留「Playwright 渲染 + pypdf 合并书签」主干，把「requests 抓取 + BS4 清洗重建 + set_content」
替换为「Playwright 直接打开原页面 + 注入少量补充打印 CSS」：

- 真实 Chromium 自动过 Cookie 挑战，无需模拟 cookie 逻辑
- 公式用站方原生 MathJax 配置渲染（配置、字体、AMS 编号零风险）
- 主题自带打印样式承担全部"去噪"，不再需要 BS4

### 流程

1. 内置 31 篇 URL 清单（支持 CLI 追加 URL）
2. 逐篇 `page.goto()` → 等 `#PostContent` 出现 → 等 MathJax 存在 → `MathJax.Hub.Queue` marker
   等待排版完成 → 等图片全部加载
3. 注入补充打印 CSS：A4 版心、中文行高、公式/代码/图片防分页截断、标题后防孤行
4. `page.pdf()`（A4，print_background，18/18/16/16mm 边距）输出单篇 `NN_标题.pdf`
5. 全部完成后 pypdf 按序合并，每篇一条书签；写 manifest.json（标题/URL/页数）供断点续跑
6. 单篇失败重试 2 次；文章间隔 1.5s；已存在单篇跳过（--force 强制重做）

### 工程

- Python venv：`playwright`、`pypdf`、`pymupdf`（验证渲染用）
- `export_spaces.py` 单脚本 + `requirements.txt` + `README.md` + `.gitignore`
- CLI：`--only 1,5,31`（样本跑）、`--force`、`--no-merge`、`--url`（追加）、`--out-dir`

## 验证

1. 样本跑 3 篇：9119（首篇）、9209（数学最重）、11428（最新）
2. pymupdf 检查：页数合理、提取文本不含原始 `$...$` LaTeX 残留、含正文关键词
3. 渲染首页为 PNG，视觉模型核对：公式成排版数学（非源码）、版面无侧栏/评论
4. 全量 31 篇后：合集书签数 = 31、总页数合理，抽页复检

## 输出

```
out/
  01_生成扩散模型漫谈（一）….pdf
  …
  31_生成扩散模型漫谈（三十一）….pdf
  生成扩散模型漫谈_合集.pdf      # 31 条书签
  manifest.json
```
