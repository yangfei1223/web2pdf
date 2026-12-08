# web2pdf — 科学空间《生成扩散模型漫谈》系列 PDF 导出

把苏剑林《科学空间》[《生成扩散模型漫谈》系列](https://spaces.ac.cn/archives/9119)
（31 篇）批量导出为**公式排版完好**的 PDF：单篇可单独翻阅 + 合集带可点击书签目录。

方案与实测依据见 `docs/plans/2026-12-08-spaces-diffusion-series-pdf-design.md`。
核心思路：Playwright 真实 Chromium 直接打开原页面（自动过站点 JS Cookie 挑战），
等待站方自托管 MathJax 2.7.9 完成公式渲染，利用 geekg 主题自带的 `@media print`
样式去掉侧栏/评论/打赏等噪音，再导出 A4 PDF，最后用 pypdf 合并并加书签。

## 安装

```shell
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chromium   # 仅当本机没有 Google Chrome 时才需要
```

脚本优先复用系统已装的 Google Chrome（`channel="chrome"`，零额外下载）；
没有 Chrome 时自动回退到 Playwright 自带的 Chromium（需执行上面最后一行）。

## 使用

```shell
# 全量 31 篇 + 合并合集（首次约 10 分钟）
.venv/bin/python export_spaces.py

# 样本试跑（第 1、5、31 篇）
.venv/bin/python export_spaces.py --only 1,5,31

# 装订成书：封面 + 引言 + 带页码目录 + 分部书签 + 页脚页码
.venv/bin/python build_book.py

# 中断后重跑：已生成的单篇自动跳过（断点续跑）
# 追加新文章（系列更新时）：
.venv/bin/python export_spaces.py --url https://spaces.ac.cn/archives/11500
```

常用参数：`--only 1,5,31` 只导指定序号 · `--force` 全部重导 · `--no-merge` 不合并 ·
`--delay` 文章间隔秒数（默认 1.5，对源站友好请勿调小）。

## 输出

```
out/
  01_生成扩散模型漫谈（一）DDPM = 拆楼 + 建楼.pdf
  …（31 个单篇）
  生成扩散模型漫谈_书.pdf        # ★ 成书：封面+引言+目录+页码，194 页
  生成扩散模型漫谈_合集.pdf      # 朴素合集（仅书签，无前言区）
  manifest.json                  # 标题/URL/页数清单，断点续跑依据
```

## 成书说明（build_book.py）

- 前言区 4 页不计页码：米色书卷风封面（含 DDPM 前向公式）、引言（来源说明 +
  五部分阅读路线 + 版权声明）、目录（带引导点页码，按五部分分组）
- 正文页脚页码从第一讲起连续编号（1–190），**与目录页码严格一致**（书籍惯例）
- PDF 书签两级嵌套：引言/目录 + 五个分部 → 各讲，点击直达
- 系列 update 后重新成书：先 `export_spaces.py --url 新文章` 再 `build_book.py`
- 打印建议：A4 纵向、双面打印；封面米色块在无法无边距打印的打印机会留白边，
  属正常现象（封面版式已按带边框设计，留白亦美观）

## 已知事实（踩坑记录）

- 站点反爬为 JS Cookie 挑战：裸 `requests.get` 首次必 403，真实浏览器无感通过
- 公式由 **MathJax 2.7.9** 客户端渲染，没有 `typesetPromise`（v3 API）；
  正确做法是在 `MathJax.Hub.Queue` 队列末尾追加回调等待
- 主题 `@media print` 自带完整去噪样式，无需清洗重建 HTML
