#!/usr/bin/env python3
"""
export_spaces.py — 批量导出科学空间系列文章为 PDF（多系列支持）。

路线（详见 docs/plans/2026-12-08-spaces-diffusion-series-pdf-design.md）：
Playwright 直接打开原页面（真实 Chromium 自动过 JS Cookie 挑战，
公式用站方自托管 MathJax 2.7.9 原生渲染）→ 注入补充打印 CSS → page.pdf()；
最后用 pypdf 按序合并并添加书签。

用法：
    .venv/bin/python export_spaces.py                        # 默认系列：生成扩散模型漫谈
    .venv/bin/python export_spaces.py --series vae           # 变分自编码器系列
    .venv/bin/python export_spaces.py --series vae --only 1,5  # 样本试跑
    .venv/bin/python export_spaces.py --url https://spaces.ac.cn/archives/XXXX  # 追加文章
    .venv/bin/python export_spaces.py --force                # 忽略已有单篇，全部重导
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path

from pypdf import PdfWriter
from playwright.sync_api import sync_playwright, Page, TimeoutError as PWTimeout

BASE = "https://spaces.ac.cn/archives"

# 已收录系列（ID 清单均已逐一验证可达；标题运行时从页面 .PostHead h1 提取）。
# 新系列：往 SERIES 加一项即可，配合 build_book.py 的 BOOKS 配置成书。
SERIES = {
    "diffusion": {
        "name": "生成扩散模型漫谈",
        "ids": [
            9119, 9152, 9164, 9181, 9209, 9228, 9245, 9246, 9257, 9262,
            9271, 9280, 9305, 9370, 9379, 9467, 9497, 9509, 9662, 9668,
            9881, 10047, 10055, 10077, 10085, 10567, 10617, 10633, 10711,
            10958, 11428,
        ],
        "dir": "out/diffusion",
        "merged": "生成扩散模型漫谈_合集.pdf",
    },
    "vae": {
        "name": "变分自编码器",
        "ids": [5253, 5343, 5383, 5887, 7381, 7725, 8404, 8791],
        "dir": "out/vae",
        "merged": "变分自编码器_合集.pdf",
    },
    "flow": {
        "name": "细水长flow",
        "ids": [5776, 5807, 5977, 6482, 10667],
        "dir": "out/flow",
        "merged": "细水长flow_合集.pdf",
    },
    "text_search": {
        "name": "搜出来的文本",
        "ids": [8062, 8084, 8119, 8194],
        "dir": "out/text_search",
        "merged": "搜出来的文本_合集.pdf",
    },
    "gan": {
        "name": "能量视角下的GAN模型",
        "ids": [6316, 6331, 6612],
        "dir": "out/gan",
        "merged": "能量视角下的GAN模型_合集.pdf",
    },
}

# 注入的补充打印样式。主题 geekg 自带的 @media print 已隐藏侧栏/评论/打赏等，
# 这里只补充：中文行高、公式/代码/图片防分页截断、代码块换行、标题后防孤行。
PRINT_CSS = """
@media print {
  #PostContent {
    font-family: -apple-system, "PingFang SC", "Noto Sans CJK SC",
                 "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    line-height: 1.85;
    font-size: 11.5pt;
  }
  #PostContent img,
  #PostContent pre,
  #PostContent blockquote,
  #PostContent table,
  #PostContent .typecho-caption,
  .MathJax_Display,
  .MathJax_Preview {
    break-inside: avoid;
    page-break-inside: avoid;
  }
  #PostContent pre {
    white-space: pre-wrap;
    word-break: break-word;
  }
  #PostContent h1, #PostContent h2, #PostContent h3, #PostContent h4,
  .PostHead h1 {
    break-after: avoid;
    page-break-after: avoid;
  }
  #PostContent img {
    max-width: 100% !important;
    height: auto;
  }
  .title-wrap h1 a { text-decoration: none; color: #000; }
  /* 隐藏小节标题后的锚点符号（如 “新的起点 #” 的 #） */
  #PostContent :is(h1, h2, h3, h4) > a[href^="#"] { display: none; }
}
"""


@dataclass
class Article:
    idx: int          # 序号（1 起，决定文件名前缀与书签顺序）
    url: str
    pdf: str = ""     # 相对 out_dir 的文件名
    title: str = ""   # 页面提取的标题
    pages: int = 0


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip().strip(".")
    return name[:80] or "untitled"


def log(msg: str) -> None:
    print(msg, flush=True)


def export_one(page: Page, art: Article, out_dir: Path) -> None:
    """在已打开的 Playwright Page 上导出一篇文章为 PDF。失败抛异常。"""
    log(f"  goto {art.url}")
    page.goto(art.url, wait_until="domcontentloaded", timeout=60_000)

    # JS Cookie 挑战会自动跳转一次；以正文容器出现为准（跨导航等待）。
    # wait_for_selector 可能因导航销毁执行上下文而失败，交给外层重试。
    page.wait_for_selector("#PostContent", timeout=30_000)

    # 提取标题（正文页的 .PostHead h1）
    art.title = page.eval_on_selector(
        ".PostHead h1", "el => el.textContent.trim()"
    ) or f"archives-{art.url.rsplit('/', 1)[-1]}"

    # —— 等 MathJax 2 排版完成（marker 模式）——
    # MathJax 2 没有 typesetPromise（那是 v3 API）；在其队列末尾追加回调，
    # 回调执行即代表此前所有排版任务（含启动排版）完成。
    try:
        page.wait_for_function(
            "() => !!(window.MathJax && window.MathJax.Hub && window.MathJax.Hub.queue)",
            timeout=20_000,
            polling=500,
        )
        # 注意：MathJax 2 的 Hub.Queue 直接接受函数作为回调项
        page.wait_for_function(
            """() => new Promise(resolve => {
                if (!window.MathJax || !MathJax.Hub) { resolve(true); return; }
                MathJax.Hub.Queue(() => resolve(true));
            })""",
            timeout=90_000,
            polling=500,
        )
    except PWTimeout:
        log("  [warn] MathJax 等待超时，按当前渲染状态导出")

    # —— 等图片加载完（坏图不阻塞，超时容忍）——
    try:
        page.wait_for_function(
            "() => Array.from(document.images).every(i => i.complete)",
            timeout=30_000,
            polling=500,
        )
    except PWTimeout:
        log("  [warn] 图片等待超时，按当前状态导出")

    # 清理标题下元数据行的噪音：去掉“N位读者”和“Kimi 引用”按钮，保留 By/作者/日期
    try:
        page.evaluate(
            """() => {
                document.querySelectorAll('#kimi').forEach(el => el.remove());
                const sub = document.querySelector('.PostHead .submitted');
                if (sub) {
                    const spans = Array.from(sub.querySelectorAll(':scope > span'))
                        .map(s => s.textContent.trim()).filter(Boolean);
                    const author = spans.find((s, i) => i > 0 && s !== 'By' && !/^\\d{4}-\\d{2}-\\d{2}$/.test(s) && !s.includes('位读者'));
                    const date = spans.find(s => /^\\d{4}-\\d{2}-\\d{2}$/.test(s));
                    sub.textContent = ['By', author, date].filter(Boolean).join(' ');
                }
            }"""
        )
    except Exception as e:
        log(f"  [warn] 元数据清理失败（不影响导出）: {type(e).__name__}")

    # 注入补充打印样式后导出
    page.add_style_tag(content=PRINT_CSS)
    page.emulate_media(media="print")
    time.sleep(0.3)  # 样式与字体应用后的短暂稳定

    pdf_name = f"{art.idx:02d}_{sanitize_filename(art.title)}.pdf"
    page.pdf(
        path=str(out_dir / pdf_name),
        format="A4",
        print_background=True,
        margin={"top": "18mm", "bottom": "18mm", "left": "16mm", "right": "16mm"},
    )
    art.pdf = pdf_name


def count_pages(pdf_path: Path) -> int:
    import pymupdf

    with pymupdf.open(pdf_path) as doc:
        return doc.page_count


def merge_pdfs(articles: list[Article], out_dir: Path, merged_name: str) -> Path:
    writer = PdfWriter()
    for art in articles:
        start = len(writer.pages)
        writer.append(str(out_dir / art.pdf))
        writer.add_outline_item(title=f"{art.idx:02d}. {art.title}", page_number=start)

    writer.add_metadata({
        "/Title": f"{merged_name.removesuffix('.pdf')}（苏剑林·科学空间）",
        "/Author": "苏剑林（原始内容）spaces.ac.cn",
    })
    merged = out_dir / merged_name
    with open(merged, "wb") as f:
        writer.write(f)
    return merged


BROWSER_FALLBACK_NOTE = "已回退到 Playwright 自带 Chromium（如未安装：playwright install chromium）"


def launch_browser(p):
    """优先复用系统 Google Chrome（channel="chrome"，官方支持，零下载），
    避免下载 Playwright 专属内核；系统无 Chrome 时回退自带内核。"""
    try:
        return p.chromium.launch(headless=True, channel="chrome")
    except Exception as e:
        log(f"[info] 系统 Chrome 不可用（{type(e).__name__}），{BROWSER_FALLBACK_NOTE}")
        return p.chromium.launch(headless=True)


def main() -> int:
    ap = argparse.ArgumentParser(description="导出科学空间系列文章为 PDF（多系列）")
    ap.add_argument("--series", default="diffusion", choices=sorted(SERIES),
                    help=f"系列名（默认 diffusion，可选：{'、'.join(sorted(SERIES))}）")
    ap.add_argument("--out-dir", default=None, help="输出目录（默认按系列配置）")
    ap.add_argument("--only", default="", help="只导出指定序号，如 1,5,31")
    ap.add_argument("--url", action="append", default=[],
                    help="追加文章 URL（排在系列之后），可多次使用")
    ap.add_argument("--force", action="store_true", help="忽略已有单篇 PDF，重新导出")
    ap.add_argument("--no-merge", action="store_true", help="只导单篇，不合并合集")
    ap.add_argument("--delay", type=float, default=1.5, help="文章间隔秒数（默认 1.5）")
    args = ap.parse_args()

    conf = SERIES[args.series]
    out_dir = Path(args.out_dir) if args.out_dir else Path(conf["dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.json"

    articles = [Article(idx=i, url=f"{BASE}/{aid}") for i, aid in enumerate(conf["ids"], 1)]
    for j, url in enumerate(args.url, len(articles) + 1):
        articles.append(Article(idx=j, url=url))

    if args.only:
        wanted = {int(x) for x in args.only.split(",") if x.strip()}
        articles = [a for a in articles if a.idx in wanted]
        log(f"样本模式：序号 {sorted(wanted)}，共 {len(articles)} 篇")

    # 断点续跑：读取 manifest 恢复标题，已有 PDF 默认跳过
    prev: dict[int, Article] = {}
    if manifest_path.exists():
        try:
            for raw in json.loads(manifest_path.read_text(encoding="utf-8")):
                prev[int(raw["idx"])] = Article(**raw)
        except Exception:
            log("[warn] manifest.json 解析失败，忽略续跑信息")

    todo: list[Article] = []
    for art in articles:
        if prev.get(art.idx):
            art.title = prev[art.idx].title
            art.pdf = prev[art.idx].pdf
        if args.force or not art.pdf or not (out_dir / art.pdf).exists():
            todo.append(art)

    log(f"共 {len(articles)} 篇，待导出 {len(todo)} 篇（间隔 {args.delay}s）\n")

    if todo:
        with sync_playwright() as p:
            browser = launch_browser(p)
            context = browser.new_context(
                viewport={"width": 1280, "height": 2000},
                # 站点检测 UA，伪装常规 Chrome
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
            )
            page = context.new_page()

            failures: list[Article] = []
            for n, art in enumerate(todo, 1):
                log(f"[{n}/{len(todo)}] #{art.idx} {art.url}")
                ok = False
                for attempt in (1, 2, 3):
                    try:
                        export_one(page, art, out_dir)
                        ok = True
                        break
                    except Exception as e:
                        log(f"  [retry {attempt}/3] {type(e).__name__}: {e}")
                        if attempt < 3:
                            time.sleep(3)
                if ok:
                    pdf_path = out_dir / art.pdf
                    art.pages = count_pages(pdf_path)
                    log(f"  -> {art.pdf}（{art.pages} 页）{art.title}")
                else:
                    failures.append(art)
                if n < len(todo):
                    time.sleep(args.delay)

            browser.close()
            if failures:
                log("\n[失败清单]")
                for art in failures:
                    log(f"  #{art.idx} {art.url}")
                # 失败的文章从合并清单剔除（保留已成功部分）

            done_ids = {a.idx for a in failures}
            articles = [a for a in articles if a.idx not in done_ids]

    # 统一为合并回填页数（含跳过的旧文件）
    for art in articles:
        if art.pdf and (out_dir / art.pdf).exists() and not art.pages:
            art.pages = count_pages(out_dir / art.pdf)

    manifest_path.write_text(
        json.dumps([asdict(a) for a in articles], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log(f"\nmanifest 已更新：{manifest_path}")

    if not args.no_merge and articles:
        log(f"\n合并 {len(articles)} 篇 → {conf['merged']}")
        merged = merge_pdfs(articles, out_dir, conf["merged"])
        total = count_pages(merged)
        log(f"合集完成：{merged}（{total} 页，{len(articles)} 条书签）")

    return 0


if __name__ == "__main__":
    sys.exit(main())
