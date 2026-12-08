# web2pdf · 科学空间系列成书工具

把苏剑林《科学空间》的[《生成扩散模型漫谈》系列](https://spaces.ac.cn/archives/9119)（31 篇）
批量导出为**公式排版完好**的 PDF，并装订成一本带封面、引言、目录和书签的"书"——
适合理论研究与打印学习。

| 成书封面 | 目录（五部分分组） |
|:---:|:---:|
| ![封面](assets/cover_preview.png) | ![目录](assets/toc_preview.png) |

> [!IMPORTANT]
> ## 版权与来源声明
>
> - 本项目导出与汇编的对象，是博主**苏剑林**发表于[《科学空间》](https://spaces.ac.cn)
>   （spaces.ac.cn / kexue.fm）的《生成扩散模型漫谈》系列原创文章，**全部文字与公式
>   的版权归苏剑林所有**。
> - 原站内容采用
>   [CC BY-NC-ND 2.5 CN](https://creativecommons.org/licenses/by-nc-nd/2.5/cn/)
>   协议（署名 · 非商业用途 · 禁止演绎），转载须遵循该协议并注明原文出处。
> - **本仓库只包含导出工具代码，不包含、也不会分发任何文章内容或生成的 PDF**——
>   生成物默认写在 `out/` 目录且已被 `.gitignore` 排除。
> - 请将本工具生成的 PDF 仅用于**个人学习存档（含打印自用）**，勿公开传播或商用；
>   想阅读原文请访问科学空间支持博主。

## 它做了什么

1. **批量导出**：内置系列 31 篇文章清单，Playwright 驱动真实 Chromium 逐篇打开原页面，
   等待 MathJax 完成公式渲染后导出 A4 PDF（断点续跑、失败重试、限速对源站友好）
2. **去噪排版**：利用 geekg 主题自带的 `@media print` 样式剔除侧栏/评论/打赏/导航，
   仅补充少量打印 CSS（中文行高、公式与代码块防分页截断）
3. **装订成书**（`build_book.py`）：米色书卷风封面 + 引言（含阅读路线）+ 带页码目录 +
   正文页脚页码 + 两级嵌套 PDF 书签

成书结构：封面 1 页 · 引言 1 页 · 目录 2 页 · 正文 190 页（31 讲，页码 1–190 与目录严格一致）。

## 快速开始

```shell
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chromium   # 仅当本机没有 Google Chrome 时才需要

# 全量导出 31 篇（约 10 分钟）
.venv/bin/python export_spaces.py

# 装订成书：封面 + 引言 + 目录 + 分部书签 + 页脚页码
.venv/bin/python build_book.py
```

常用参数：`--only 1,5,31` 样本试跑 · `--force` 全部重导 · `--no-merge` 不合并 ·
`--url <链接>` 追加新文章 · `--delay` 文章间隔秒数（默认 1.5，请勿调小）。

输出在 `out/`：31 个单篇 PDF + `生成扩散模型漫谈_书.pdf`（成书）+
`生成扩散模型漫谈_合集.pdf`（朴素合集）+ `manifest.json`（断点续跑清单）。

## 系列更新后

```shell
.venv/bin/python export_spaces.py --url https://spaces.ac.cn/archives/新文章ID
.venv/bin/python build_book.py
```

书会自动重排：新讲归入对应部分，目录页码与页脚页码重新对齐。

## 技术要点与踩坑记录

对科学空间这类"客户端渲染公式"的博客做批量 PDF 归档，实测有四个坑：

| 坑 | 事实与解法 |
|---|---|
| 反爬 | JS Cookie 挑战：裸 `requests.get` 首次必 403；真实 Chromium 无感通过 |
| MathJax 版本 | 站点用自托管 **MathJax 2.7.9**，没有 v3 的 `typesetPromise`；正确做法是在 `MathJax.Hub.Queue` 队列末尾追加回调等待排版完成 |
| 清洗重建 HTML | 完全不必要：geekg 主题自带 `@media print` 样式（隐藏侧栏/评论/打赏等），`page.pdf()` 直接输出干净版面 |
| 浏览器内核 | 不必下载 Playwright 专属内核：`launch(channel="chrome")` 复用系统 Chrome 即可 |

设计依据与验证过程详见
[docs/plans/2026-12-08-spaces-diffusion-series-pdf-design.md](docs/plans/2026-12-08-spaces-diffusion-series-pdf-design.md)
（含公式渲染双层校验：文本层 LaTeX 残留扫描 + 视觉模型抽页复核）。

## 打印建议

A4 纵向、双面打印；前言区不计页码，正文页码从第 1 讲起连续编号（书籍惯例）。
封面米色色块在无法无边距打印的家用打印机会留白边，属正常现象（封面按带边框设计，留白亦美观）。
