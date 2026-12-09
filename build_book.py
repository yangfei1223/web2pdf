#!/usr/bin/env python3
"""
build_book.py — 把已导出的系列单篇 PDF 装订成“书”：
封面 + 引言 + 带页码目录 + 分部书签 + 全书页脚页码（多系列支持）。

书籍惯例：封面/引言/目录不计页码；正文（第一讲起）页脚页码从 1 连续编号，
目录中的页码与页脚页码严格对应（PDF 书签则指向物理页，可直接跳转）。

用法：
    .venv/bin/python build_book.py                 # 默认：生成扩散模型漫谈
    .venv/bin/python build_book.py --series vae    # 变分自编码器成书
    .venv/bin/python export_spaces.py --series vae # 先更新单篇（如系列有新文章）
    .venv/bin/python build_book.py --series vae    # 再重新装订
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pymupdf
from pypdf import PdfWriter
from playwright.sync_api import sync_playwright

# ---------------------------------------------------------------------------
# 各系列成书配置（与 export_spaces.py 的 SERIES 键一致）
#   cover: 封面元素；route: 引言·阅读路线（intro + 条目 + 可选提示框）
#   parts: [(部分名, 首讲, 末讲), …]；为空表示不分组（目录/书签平铺）
#   strip: 目录条目去掉的系列名前缀（正则）
# ---------------------------------------------------------------------------
BOOKS = {
    "diffusion": {
        "dir": Path("out/diffusion"),
        "book": "生成扩散模型漫谈_书.pdf",
        "cover": {
            "title_lines": ["生成扩散", "模型漫谈"],
            "subtitle": "从“拆楼与建楼”的直觉<br>到概率流的统一图景",
            "formula": "x<sub>t</sub> = α<sub>t</sub> x<sub>t−1</sub> + β<sub>t</sub> ε<sub>t</sub> ,"
                       "&nbsp;&nbsp;&nbsp; ε<sub>t</sub> ~ N(0, I)",
            "volumes": "全三十一讲", "years": "2022.06 — 2025.11",
        },
        "route": {
            "intro": "这个系列最大的特色，是坚持“大白话的直觉 + 不跳步的推导”两条腿走路："
                     "先给出人人能懂的类比（拆楼与建楼），再一步步走到变分推断、随机微分方程、"
                     "得分匹配与概率流 ODE 等硬核数学。目录中的五个部分即是一条现成的阅读路线：",
            "items": [
                "<b>第一部分（第 1–4 讲）</b>：先精读，把前向加噪与逆向去噪的随机变量关系、"
                "方差消元与损失化简亲手推一遍，不跳步；",
                "<b>第二、三部分（第 5–11 讲）</b>：进入连续时间框架与各类扩展，"
                "重点对照每一步推导所依赖的条件分布假设；",
                "<b>第四部分（第 12–18 讲）</b>：方法论核心，关注“构建 ODE 的一般步骤”"
                "这条反复出现的主线，以及得分匹配的几何解释；",
                "<b>第五部分（第 19–31 讲）</b>：面向应用的前沿，各讲相对独立，可按兴趣选读。",
            ],
            "tip": "阅读推导时，注意分辨每一讲的参数化目标——预测噪声 ε、预测 x<sub>0</sub>，"
                   "还是预测速度场/漂移项。这是贯通全系列的一条暗线，也是各家论文相互转换的钥匙。",
        },
        "parts": [
            ("第一部分 · 直觉与离散框架", 1, 4),
            ("第二部分 · 连续时间的一般框架", 5, 6),
            ("第三部分 · 完善与扩展", 7, 11),
            ("第四部分 · ODE 方法论与得分匹配", 12, 18),
            ("第五部分 · 应用与前沿", 19, 31),
        ],
        "strip": r"^生成扩散模型漫谈（[零一二三四五六七八九十百]+）：?",
    },
    "vae": {
        "dir": Path("out/vae"),
        "book": "变分自编码器_书.pdf",
        "cover": {
            "title_lines": ["变分自编码器"],
            "subtitle": "从“原来是这么一回事”的直觉<br>到贝叶斯、几何与球面上的理解",
            "formula": "L = E<sub>q(z|x)</sub>[log p(x|z)] − KL(q(z|x) ‖ p(z))",
            "volumes": "全八讲", "years": "2018.03 — 2021.12",
        },
        "route": {
            "intro": "这个系列是中文圈流传最广的 VAE 教程之一：从“大白话”直觉出发，"
                     "经贝叶斯观点的严格推导，再一路延伸到几何与球面视角。三个部分对应三个台阶：",
            "items": [
                "<b>第一部分（第 1–3 讲）</b>：经典三部曲——直觉、贝叶斯推导、“这样做为什么能成”，"
                "请把 ELBO 的来龙去脉亲手推一遍，不跳步；",
                "<b>第二部分（第 4–5 讲）</b>：面向应用——一步到位的聚类方案，"
                "以及用 BN 缓解 NLP 中“KL 散度消失”的实用技巧；",
                "<b>第三部分（第 6–8 讲）</b>：进阶视角——几何理解、球面上的 vMF-VAE、"
                "估计样本概率密度，可按兴趣选读。",
            ],
            "tip": "贯穿全系列的暗线，是“重构项与 KL 项的取舍”以及先验 p(z) 的选择；"
                   "读完后接《生成扩散模型漫谈》第二讲（DDPM = 自回归式VAE），前后呼应。",
        },
        "parts": [
            ("第一部分 · 直觉与推导", 1, 3),
            ("第二部分 · 模型与应用", 4, 5),
            ("第三部分 · 进阶视角", 6, 8),
        ],
        "strip": r"^变分自编码器（[零一二三四五六七八九十百]+）：?",
    },
    "flow": {
        "dir": Path("out/flow"),
        "book": "细水长flow_书.pdf",
        "cover": {
            "title_lines": ["细水长flow"],
            "subtitle": "从 NICE 到 TARFLOW<br>可逆生成模型的传承与升华",
            "formula": "log p(x) = log p(z) + log |det ∂z/∂x|",
            "volumes": "全五讲", "years": "2018.08 — 2025.01",
        },
        "route": {
            "intro": "五篇文章横跨 2018—2025 年，恰好覆盖流模型从兴起到“满血归来”的完整周期：",
            "items": [
                "<b>第一部分（第 1–3 讲）</b>：经典流模型——NICE 入门、RealNVP 与 Glow 的"
                "传承与升华、f-VAEs 的联姻，抓住“可逆变换 + 雅可比行列式”这条主线；",
                "<b>第二部分（第 4–5 讲）</b>：深化与回归——极致暴力的可逆 ResNet，"
                "以及 2025 年“满血归来”的 TARFLOW。",
            ],
            "tip": "流模型的一切代价都集中在雅可比行列式的计算上——"
                   "每一讲本质上都在回答“如何让行列式算得动”这个问题。",
        },
        "parts": [
            ("第一部分 · 经典流模型", 1, 3),
            ("第二部分 · 深化与回归", 4, 5),
        ],
        "strip": r"^细水长flow之",
    },
    "text_search": {
        "dir": Path("out/text_search"),
        "book": "搜出来的文本_书.pdf",
        "cover": {
            "title_lines": ["搜出来的文本"],
            "subtitle": "把“生成”化为“搜索”<br>让语言模型带上约束的艺术",
            "formula": "y* = argmax<sub>y</sub> p(y | x, c)",
            "volumes": "全四讲", "years": "2021.01 — 2021.02",
        },
        "route": {
            "intro": "这个短系列讨论一个反常规的思路：与其让模型自由生成，"
                     "不如把生成化为带约束的搜索与采样。四讲层层递进：",
            "items": [
                "<b>第 1–2 讲</b>：建立框架——从文本生成到搜索采样，MCMC 与模拟退火；",
                "<b>第 3–4 讲</b>：落地 BERT 时代——基于 BERT 的文本采样，"
                "以及通过“增、删、改”来用词造句。",
            ],
            "tip": None,
        },
        "parts": [],  # 4 讲紧凑系列，目录与书签平铺
        "strip": r"^【搜出来的文本】[^（]*（[零一二三四五六七八九十百]+）?",
    },
    "gan": {
        "dir": Path("out/gan"),
        "book": "能量视角下的GAN模型_书.pdf",
        "cover": {
            "title_lines": ["能量视角下的", "GAN模型"],
            "subtitle": "GAN ＝ “挖坑”＋“跳坑”<br>把对抗博弈翻译成能量语言",
            "formula": "min<sub>G</sub> max<sub>D</sub> E[log D(x)] + E[log(1 − D(G(z)))]",
            "volumes": "全三讲", "years": "2019.01 — 2019.05",
        },
        "route": {
            "intro": "三部曲短小精悍，适合一口气读完。它把 GAN 的对抗博弈翻译成能量语言：",
            "items": [
                "<b>第 1 讲</b>：GAN ＝ “挖坑”＋“跳坑”的直观图像；",
                "<b>第 2 讲</b>：GAN ＝ “分析”＋“采样”的数学等价；",
                "<b>第 3 讲</b>：生成模型 = 能量模型的统一视角。",
            ],
            "tip": "这个能量视角正是《生成扩散模型漫谈》开篇的重要前置——两卷对照阅读，收获更大。",
        },
        "parts": [],  # 3 讲紧凑系列，目录与书签平铺
        "strip": r"^能量视角下的GAN模型（[零一二三四五六七八九十百]+）：?",
    },
}

BASE_CSS = """
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: "PingFang SC", "Hiragino Sans GB", "Songti SC",
                 "Noto Sans CJK SC", "Microsoft YaHei", sans-serif;
    color: #26211a;
    font-size: 11.5pt;
  }
"""


def cover_html(c: dict) -> str:
    title = "<br>".join(c["title_lines"])
    return f"""<!DOCTYPE html>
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
    <h1 class="title">{title}</h1>
    <div class="subtitle">{c["subtitle"]}</div>
  </div>
  <div>
    <div class="formula">{c["formula"]}</div>
    <div class="divider"></div>
    <div class="volumes">{c["volumes"]}</div>
    <div class="years">{c["years"]}</div>
  </div>
  <div>
    <div class="author">苏剑林&nbsp;著</div>
    <div class="footnote">spaces.ac.cn · 个人学习汇编 · 版权归原作者所有</div>
  </div>
</div>
</body></html>"""


def preface_html(series_name: str, n_arts: int, route: dict) -> str:
    items = "\n".join(f"<li>{x}</li>" for x in route["items"])
    tip = ""
    if route.get("tip"):
        tip = f'<div class="tip"><p><b>学习提示</b>：{route["tip"]}</p></div>'
    return f"""<!DOCTYPE html>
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
<p>本卷汇编自苏剑林撰写的博客系列《{series_name}》（科学空间，
<em>spaces.ac.cn</em>），收录其中的 {n_arts} 篇文章，按发表顺序排列。
导出过程保留了原文的公式排版、图表、代码与超链接样式；
正文页脚页码自第一讲起连续编号，与目录页码严格对应，各讲亦可经 PDF 书签直达。</p>

<h2>二、系列脉络与阅读路线</h2>
<p>{route["intro"]}</p>
<ol>
{items}
</ol>
{tip}
<h2>三、版权说明</h2>
<p>本系列全部文字与公式的版权为原作者苏剑林所有，科学空间
（spaces.ac.cn / kexue.fm）保留一切权利。本卷仅为个人学习存档（含打印自用），
请勿用于商业用途或公开传播；引用或转载请遵循原文页面的版权声明，并注明原文链接。</p>
</body></html>"""


def toc_html(entries: list[dict], parts: list[tuple]) -> str:
    """entries: [{'no': 1, 'title': '…', 'page': 1}, …]；parts 为空则平铺"""
    rows = []
    if parts:
        for name, first, last in parts:
            rows.append(f'<div class="part">{name}</div>')
            for e in entries:
                if first <= e["no"] <= last:
                    rows.append(entry_row(e))
    else:
        rows.append('<div class="part">各讲目录</div>')
        rows.extend(entry_row(e) for e in entries)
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
  .row {{ display: flex; align-items: baseline; padding: 2px 2px 2px 14px;
         break-inside: avoid; page-break-inside: avoid; }}
  .no {{ font-size: 10pt; color: #8b5a2b; font-weight: 600; width: 30px;
        flex: none; letter-spacing: 0.05em; }}
  .etitle {{ font-size: 11pt; flex: none; max-width: 78%; }}
  .dots {{ flex: 1; border-bottom: 1.5px dotted #b0a488; margin: 0 6px 3px 6px; }}
  .pg {{ font-size: 10.5pt; color: #4a4234; font-weight: 600; flex: none; }}
</style></head><body>
<h1>目&nbsp;&nbsp;录</h1>
{body}
</body></html>"""


def entry_row(e: dict) -> str:
    return (f'<div class="row"><span class="no">{e["no"]:02d}</span>'
            f'<span class="etitle">{e["title"]}</span>'
            f'<span class="dots"></span>'
            f'<span class="pg">{e["page"]}</span></div>')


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
    ap = argparse.ArgumentParser(description="把系列单篇 PDF 装订成书")
    ap.add_argument("--series", default="diffusion", choices=sorted(BOOKS),
                    help=f"系列名（默认 diffusion，可选：{'、'.join(sorted(BOOKS))}）")
    args = ap.parse_args()

    conf = BOOKS[args.series]
    series_dir: Path = conf["dir"]
    manifest_path = series_dir / "manifest.json"
    book_path: Path = series_dir / conf["book"]
    front_dir = series_dir / "_front"

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    articles = sorted(manifest, key=lambda m: m["idx"])
    n_arts = len(articles)
    print(f"[{args.series}] 装订 {n_arts} 篇（来自 {manifest_path}）")

    # 复核各篇页数并计算正文内页码起点（第 k 篇从 cumulative+1 页开始）
    for m in articles:
        with pymupdf.open(series_dir / m["pdf"]) as d:
            m["pages"] = d.page_count
    cumulative = 0
    for m in articles:
        m["start"] = cumulative + 1
        cumulative += m["pages"]

    # 目录条目（页码 = 正文页码，与页脚盖章一致）
    strip_re = re.compile(conf["strip"])
    entries = [
        {"no": m["idx"], "title": strip_re.sub("", m["title"]).strip(), "page": m["start"]}
        for m in articles
    ]

    front_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel="chrome")
        page = browser.new_page(viewport={"width": 900, "height": 1273})  # ≈A4@96dpi
        cover_pages = render_html_pdf(page, cover_html(conf["cover"]), front_dir / "cover.pdf")
        preface_pages = render_html_pdf(
            page, preface_html(_series_name(args.series), n_arts, conf["route"]),
            front_dir / "preface.pdf")
        toc_pages = render_html_pdf(page, toc_html(entries, conf["parts"]), front_dir / "toc.pdf")
        browser.close()
    front_pages = cover_pages + preface_pages + toc_pages
    print(f"前言区：封面 {cover_pages} 页 + 引言 {preface_pages} 页 + 目录 {toc_pages} 页")

    # 合并：前言 + 各篇；书签分部嵌套（parts 为空则平铺）
    writer = PdfWriter()
    for f in ("cover.pdf", "preface.pdf", "toc.pdf"):
        writer.append(str(front_dir / f))
    writer.add_outline_item(title="引言", page_number=cover_pages)
    writer.add_outline_item(title="目录", page_number=cover_pages + preface_pages)
    if conf["parts"]:
        for name, first, last in conf["parts"]:
            arts = [m for m in articles if first <= m["idx"] <= last]
            if not arts:
                continue
            parent = writer.add_outline_item(
                title=name, page_number=front_pages + arts[0]["start"] - 1)
            for m in arts:
                writer.add_outline_item(
                    title=f"{m['idx']:02d} {m['title']}",
                    page_number=front_pages + m["start"] - 1, parent=parent)
    else:
        for m in articles:
            writer.add_outline_item(
                title=f"{m['idx']:02d} {m['title']}",
                page_number=front_pages + m["start"] - 1)
    for m in articles:
        writer.append(str(series_dir / m["pdf"]))
    writer.add_metadata({
        "/Title": f"{conf['book'].removesuffix('.pdf')}（苏剑林 · 科学空间）",
        "/Author": "苏剑林（原始内容）spaces.ac.cn",
    })

    tmp = front_dir / "_merged_tmp.pdf"
    with open(tmp, "wb") as f:
        writer.write(f)

    # 正文页脚盖章页码 → 成书
    stamp_page_numbers(tmp, book_path, front_pages)
    tmp.unlink()

    with pymupdf.open(book_path) as doc:
        total = doc.page_count
        toc = doc.get_toc()
    expect_total = front_pages + cumulative
    assert total == expect_total, f"页数不符：{total} != 前言{front_pages} + 正文{cumulative}"
    expect_bm = 2 + n_arts + len(conf["parts"])
    assert len(toc) == expect_bm, f"书签数异常：{len(toc)} != {expect_bm}"
    print(f"成书：{book_path}（{total} 页 = 前言 {front_pages} + 正文 {cumulative}；"
          f"书签 {len(toc)} 条）")
    print(f"目录页码基准：第一讲第 1 页 = 物理第 {front_pages + 1} 页")
    return 0


def _series_name(key: str) -> str:
    """系列中文名（与 export_spaces.SERIES 保持一致；避免循环导入，此处单独维护）"""
    NAMES = {
        "diffusion": "生成扩散模型漫谈", "vae": "变分自编码器", "flow": "细水长flow",
        "text_search": "搜出来的文本", "gan": "能量视角下的GAN模型",
    }
    return NAMES[key]


if __name__ == "__main__":
    sys.exit(main())
