#!/usr/bin/env python3
"""
build_book.py — 把已导出的 31 篇单篇 PDF 装订成“书”：
封面 + 引言 + 带页码目录 + 分部书签 + 全书页脚页码。

书籍惯例：封面/引言/目录不计页码；正文（第一讲起）页脚页码从 1 连续编号，
目录中的页码与页脚页码严格对应（PDF 书签则指向物理页，可直接跳转）。

用法：
    .venv/bin/python build_book.py            # 读取 out/manifest.json 装订成书
    .venv/bin/python export_spaces.py         # 先更新单篇（如系列有新文章）
    .venv/bin/python build_book.py            # 再重新装订
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pymupdf
from pypdf import PdfWriter
from playwright.sync_api import sync_playwright

OUT = Path("out")
FRONT_DIR = OUT / "_front"
BOOK = OUT / "生成扩散模型漫谈_书.pdf"
MANIFEST = OUT / "manifest.json"

# 五个分部（首尾讲序号 + 一句话导读，供引言与目录使用）。划分保持讲次连续。
PARTS = [
    ("第一部分 · 直觉与离散框架", 1, 4,
     "DDPM 的“拆楼—建楼”直觉、自回归式 VAE 视角、贝叶斯去噪，以及去除马尔可夫假设的 DDIM 高观点。"),
    ("第二部分 · 连续时间的一般框架", 5, 6,
     "把扩散过程从离散时间推广到 SDE 与 ODE，得到统摄后续所有内容的一般框架。"),
    ("第三部分 · 完善与扩展", 7, 11,
     "最优方差估计（上/下）、条件控制生成，以及统一扩散模型的理论篇与应用篇。"),
    ("第四部分 · ODE 方法论与得分匹配", 12, 18,
     "从“硬刚”扩散 ODE、万有引力类比到构建 ODE 的一般步骤（上/中/下）；"
     "并以 W 距离与条件得分匹配深化得分理论。"),
    ("第五部分 · 应用与前沿", 19, 31,
     "GAN 视角、采样加速、信噪比与大图生成、蒸馏、步长条件、一致性模型、离散编码等前沿进展。"),
]

BASE_CSS = """
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: "PingFang SC", "Hiragino Sans GB", "Songti SC",
                 "Noto Sans CJK SC", "Microsoft YaHei", sans-serif;
    color: #26211a;
    font-size: 11.5pt;
  }
  .accent { color: #8b5a2b; }
"""

COVER_HTML = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><style>{BASE_CSS}
  body {{ height: 100vh; }}
  .cover {{
    height: 100%;
    background: #f5f0e2;
    border: 1px solid #d8cdb4;
    outline: 3px double #a4906b;
    outline-offset: -14px;
    display: flex; flex-direction: column;
    align-items: center; justify-content: space-between;
    padding: 64px 48px 56px;
    text-align: center;
  }}
  .masthead {{
    font-size: 11pt; letter-spacing: 0.35em; color: #7a6f5f;
    padding-bottom: 12px; border-bottom: 2px solid #a4906b;
  }}
  .title {{
    font-family: "Songti SC", "Noto Serif CJK SC", serif;
    font-size: 46pt; font-weight: 700; letter-spacing: 0.12em;
    line-height: 1.25; margin: 20px 0 6px;
  }}
  .subtitle {{
    font-family: "Songti SC", "Noto Serif CJK SC", serif;
    font-size: 14pt; color: #4a4234; letter-spacing: 0.08em; line-height: 1.9;
  }}
  .formula {{
    font-family: "Times New Roman", "STIX Two Text", serif;
    font-style: italic; font-size: 13.5pt; color: #26211a;
    background: #fbf8ee; border: 1px solid #d8cdb4;
    padding: 14px 26px; margin: 8px 0;
  }}
  .formula sub {{ font-size: 70%; }}
  .divider {{ width: 56px; border-top: 2px solid #a4906b; margin: 14px auto; }}
  .volumes {{ font-size: 13pt; letter-spacing: 0.3em; color: #4a4234; }}
  .years {{ font-size: 10.5pt; letter-spacing: 0.2em; color: #7a6f5f; margin-top: 6px; }}
  .author {{
    font-family: "Songti SC", "Noto Serif CJK SC", serif;
    font-size: 17pt; letter-spacing: 0.25em; margin-top: 10px;
  }}
  .footnote {{ font-size: 8.5pt; color: #8a7f6c; letter-spacing: 0.06em; }}
</style></head><body>
<div class="cover">
  <div>
    <div class="masthead">科学空间 · SCIENTIFIC SPACES</div>
    <h1 class="title">生成扩散<br>模型漫谈</h1>
    <div class="subtitle">从“拆楼与建楼”的直觉<br>到概率流的统一图景</div>
  </div>
  <div>
    <div class="formula">x<sub>t</sub> = α<sub>t</sub> x<sub>t−1</sub> + β<sub>t</sub> ε<sub>t</sub> ,&nbsp;&nbsp;&nbsp; ε<sub>t</sub> ~ N(0, I)</div>
    <div class="divider"></div>
    <div class="volumes">全三十一讲</div>
    <div class="years">2022.06 — 2025.11</div>
  </div>
  <div>
    <div class="author">苏剑林&nbsp;著</div>
    <div class="footnote">spaces.ac.cn · 个人学习汇编 · 版权归原作者所有</div>
  </div>
</div>
</body></html>"""

PREFACE_HTML = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><style>{BASE_CSS}
  body {{ line-height: 2.0; text-align: justify; }}
  h1 {{
    font-family: "Songti SC", "Noto Serif CJK SC", serif;
    font-size: 24pt; letter-spacing: 0.3em; text-align: center;
    margin: 18px 0 30px;
  }}
  h2 {{
    font-size: 13.5pt; letter-spacing: 0.15em; color: #8b5a2b;
    margin: 22px 0 10px; padding-bottom: 5px;
    border-bottom: 2px solid #efe6d0;
  }}
  p {{ margin-bottom: 10px; text-indent: 2em; }}
  ol {{ margin: 4px 0 10px 2em; }}
  ol li {{ margin-bottom: 8px; }}
  .tip {{
    background: #fbf8ee; border-left: 3px solid #a4906b;
    padding: 10px 14px; margin: 12px 0 4px; font-size: 10.5pt; line-height: 1.9;
  }}
  .tip p {{ text-indent: 0; margin: 0; }}
  em {{ font-style: normal; color: #8b5a2b; font-weight: 600; }}
</style></head><body>
<h1>引&nbsp;&nbsp;言</h1>

<h2>一、关于本卷</h2>
<p>本卷汇编自苏剑林撰写的博客系列《生成扩散模型漫谈》（科学空间，
<em>spaces.ac.cn</em>），收录 2022 年 6 月至 2025 年 11 月间发表的全部三十一篇文章，
按发表顺序排列。导出过程保留了原文的公式排版、图表、代码与超链接样式；
正文页脚页码自第一讲起连续编号，与目录页码严格对应，各讲亦可经 PDF 书签直达。</p>

<h2>二、系列脉络与阅读路线</h2>
<p>这个系列最大的特色，是坚持“大白话的直觉 + 不跳步的推导”两条腿走路：
先给出人人能懂的类比（拆楼与建楼），再一步步走到变分推断、随机微分方程、
得分匹配与概率流ODE等硬核数学。目录中的五个部分即是一条现成的阅读路线：</p>
<ol>
  <li><b>第一部分（第 1–4 讲）</b>：先精读，把前向加噪与逆向去噪的随机变量关系、
  方差消元与损失化简亲手推一遍，不跳步；</li>
  <li><b>第二、三部分（第 5–11 讲）</b>：进入连续时间框架与各类扩展，
  重点对照每一步推导所依赖的条件分布假设；</li>
  <li><b>第四部分（第 12–18 讲）</b>：方法论核心，关注“构建 ODE 的一般步骤”
  这条反复出现的主线，以及得分匹配的几何解释；</li>
  <li><b>第五部分（第 19–31 讲）</b>：面向应用的前沿，各讲相对独立，可按兴趣选读。</li>
</ol>
<div class="tip"><p><b>学习提示</b>：阅读推导时，注意分辨每一讲的参数化目标——预测噪声
ε、预测 x<sub>0</sub>，还是预测速度场/漂移项。这是贯通全系列的一条暗线，
也是各家论文相互转换的钥匙。</p></div>

<h2>三、版权说明</h2>
<p>本系列全部文字与公式的版权为原作者苏剑林所有，科学空间
（spaces.ac.cn / kexue.fm）保留一切权利。本卷仅为个人学习存档（含打印自用），
请勿用于商业用途或公开传播；引用或转载请遵循原文页面的版权声明，并注明原文链接。</p>
</body></html>"""


def toc_html(entries: list[dict]) -> str:
    """entries: [{'no': 1, 'title': '…', 'page': 1}, …] 按 PARTS 分组渲染"""
    rows = []
    for name, first, last, _desc in PARTS:
        rows.append(f'<div class="part">{name}</div>')
        for e in entries:
            if first <= e["no"] <= last:
                rows.append(
                    f'<div class="row"><span class="no">{e["no"]:02d}</span>'
                    f'<span class="etitle">{e["title"]}</span>'
                    f'<span class="dots"></span>'
                    f'<span class="pg">{e["page"]}</span></div>'
                )
    body = "\n".join(rows)
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><style>{BASE_CSS}
  body {{ line-height: 1.55; }}
  h1 {{
    font-family: "Songti SC", "Noto Serif CJK SC", serif;
    font-size: 22pt; letter-spacing: 0.5em; text-align: center;
    margin: 14px 0 26px;
  }}
  .part {{
    font-weight: 700; font-size: 12.5pt; letter-spacing: 0.08em;
    color: #26211a; margin: 16px 0 7px; padding: 3px 0 3px 10px;
    border-left: 4px solid #8b5a2b; background: #f5f0e2;
  }}
  .row {{ display: flex; align-items: baseline; padding: 2px 2px 2px 14px; }}
  .no {{ font-size: 10pt; color: #8b5a2b; font-weight: 600; width: 30px;
        flex: none; letter-spacing: 0.05em; }}
  .etitle {{ font-size: 11pt; flex: none; max-width: 78%; }}
  .dots {{ flex: 1; border-bottom: 1.5px dotted #b0a488; margin: 0 6px 3px 6px; }}
  .pg {{ font-size: 10.5pt; color: #4a4234; font-weight: 600; flex: none; }}
  .row {{ break-inside: avoid; page-break-inside: avoid; }}
</style></head><body>
<h1>目&nbsp;&nbsp;录</h1>
{body}
</body></html>"""


def strip_series_prefix(title: str) -> str:
    """去掉书名前缀：生成扩散模型漫谈（十二）：“硬刚”扩散ODE → “硬刚”扩散ODE"""
    return re.sub(r"^生成扩散模型漫谈（[零一二三四五六七八九十百]+）：?", "", title).strip()


def render_html_pdf(page, html: str, path: Path) -> int:
    """用 Playwright 渲染前言页（无外部资源，无需等待网络/公式）→ 返回页数"""
    page.set_content(html, wait_until="domcontentloaded")
    page.pdf(
        path=str(path),
        format="A4",
        print_background=True,
        margin={"top": "18mm", "bottom": "18mm", "left": "16mm", "right": "16mm"},
    )
    with pymupdf.open(path) as doc:
        return doc.page_count


def stamp_page_numbers(src: Path, dst: Path, front_pages: int) -> None:
    """正文页脚居中盖章页码：第 front_pages 物理页（0 基）起为第 1 页"""
    doc = pymupdf.open(src)
    for i in range(front_pages, doc.page_count):
        n = str(i - front_pages + 1)
        w = pymupdf.get_text_length(n, fontname="helv", fontsize=9)
        page = doc[i]
        page.insert_text(
            ((page.rect.width - w) / 2, page.rect.height - 24), n,
            fontname="helv", fontsize=9, color=(0.45, 0.42, 0.36),
        )
    doc.save(dst, garbage=3, deflate=True)
    doc.close()


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    articles = sorted(manifest, key=lambda m: m["idx"])
    n_arts = len(articles)
    print(f"装订 {n_arts} 篇（来自 {MANIFEST}）")

    # 复核各篇页数并计算正文内页码起点（第 k 篇从 cumulative+1 页开始）
    for m in articles:
        with pymupdf.open(OUT / m["pdf"]) as d:
            m["pages"] = d.page_count
    cumulative = 0
    for m in articles:
        m["start"] = cumulative + 1
        cumulative += m["pages"]

    # 目录条目（页码 = 正文页码，与页脚盖章一致）
    entries = [
        {"no": m["idx"], "title": strip_series_prefix(m["title"]), "page": m["start"]}
        for m in articles
    ]

    FRONT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel="chrome")
        page = browser.new_page(viewport={"width": 900, "height": 1273})  # ≈A4@96dpi
        cover_pages = render_html_pdf(page, COVER_HTML, FRONT_DIR / "cover.pdf")
        preface_pages = render_html_pdf(page, PREFACE_HTML, FRONT_DIR / "preface.pdf")
        toc_pages = render_html_pdf(page, toc_html(entries), FRONT_DIR / "toc.pdf")
        browser.close()
    front_pages = cover_pages + preface_pages + toc_pages
    print(f"前言区：封面 {cover_pages} 页 + 引言 {preface_pages} 页 + 目录 {toc_pages} 页")

    # 合并：前言 + 31 篇；书签分部嵌套
    writer = PdfWriter()
    for f in ("cover.pdf", "preface.pdf", "toc.pdf"):
        writer.append(str(FRONT_DIR / f))
    # 前言区书签（物理页 0 基）
    writer.add_outline_item(title="引言", page_number=cover_pages)
    writer.add_outline_item(title="目录", page_number=cover_pages + preface_pages)
    for name, first, last, _ in PARTS:
        arts = [m for m in articles if first <= m["idx"] <= last]
        if not arts:
            continue
        parent = writer.add_outline_item(
            title=name,
            page_number=front_pages + arts[0]["start"] - 1,  # 0 基物理页
        )
        for m in arts:
            writer.add_outline_item(
                title=f"{m['idx']:02d} {m['title']}",
                page_number=front_pages + m["start"] - 1,
                parent=parent,
            )
    for m in articles:
        writer.append(str(OUT / m["pdf"]))
    writer.add_metadata({
        "/Title": "生成扩散模型漫谈（全 31 讲 · 苏剑林 · 科学空间）",
        "/Author": "苏剑林（原始内容）spaces.ac.cn",
    })

    tmp = FRONT_DIR / "_merged_tmp.pdf"
    with open(tmp, "wb") as f:
        writer.write(f)

    # 正文页脚盖章页码 → 成书
    stamp_page_numbers(tmp, BOOK, front_pages)
    tmp.unlink()

    with pymupdf.open(BOOK) as doc:
        total = doc.page_count
        toc = doc.get_toc()
    expect_total = front_pages + cumulative
    assert total == expect_total, f"页数不符：{total} != 前言{front_pages} + 正文{cumulative}"
    assert len(toc) == 2 + n_arts + len(PARTS), f"书签数异常：{len(toc)}"
    print(f"成书：{BOOK}（{total} 页 = 前言 {front_pages} + 正文 {cumulative}；"
          f"书签 {len(toc)} 条）")
    print(f"目录页码基准：第一讲第 1 页 = 物理第 {front_pages + 1} 页")
    return 0


if __name__ == "__main__":
    sys.exit(main())
