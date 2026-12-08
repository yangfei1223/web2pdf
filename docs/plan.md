针对苏剑林《科学空间》的《生成扩散模型漫谈》系列，采用 **Playwright 无头浏览器 + BeautifulSoup 清洗 + pypdf 合并** 是最稳妥的批量归档方案：既能剔除侧边栏、评论区和打赏按钮，又能让浏览器完整执行前端公式渲染脚本后再导出矢量 PDF，避免公式变成源码或被分页截断。

以下是完整的实施步骤与可直接运行的脚本。

### 一、 环境准备

建议使用独立的 Python 环境（例如 Conda/Miniforge 虚拟环境）安装依赖，并下载 Playwright 所需的 Chromium 浏览器内核：

Bash

```shell
pip install requests beautifulsoup4 playwright pypdf
playwright install chromium
```

### 二、 核心实现思路

1. **提取纯净正文容器**：《科学空间》的文章正文通常包裹在特定的文章容器内，抓取时过滤掉导航栏、侧边栏、文末版权/打赏及评论区节点。
2. **保留公式与图片资源**：不要在抓取阶段强行破坏原有的公式 DOM 节点（如 MathJax 容器或原始 LaTeX 文本），而是交由真实 Chromium 引擎加载渲染；相对路径的图片或资源通过 `urljoin` 补全为绝对 URL。
3. **等待渲染完成后导出 PDF**：Playwright 打开页面后，等待网络空闲并滚动触发懒加载/公式排版，随后通过 `page.pdf()` 以 A4 或 Letter 版式、打印背景开启的方式生成单篇 PDF。
4. **按顺序合并并生成书签**：按系列文章顺序遍历生成单篇 PDF，最后用 `pypdf.PdfWriter` 合并为一个总 PDF，并为每一篇添加书签目录。

### 三、 完整自动化脚本

你可以将以下代码保存为 `export_spaces_series.py`，传入你要归档的文章 URL 列表即可运行：

Python

```python
import os
import re
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from pypdf import PdfWriter


def sanitize_filename(name: str) -> str:
    """清理文件名中的非法字符"""
    return re.sub(r'[\\/:*?"<>|]+', "_", name).strip()


def build_clean_html(url: str, timeout: int = 20) -> tuple[str, str]:
    """抓取网页并提取清洗后的核心正文 HTML 与文章标题"""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    }
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding or "utf-8"

    soup = BeautifulSoup(resp.text, "html.parser")

    # 提取标题
    title_tag = soup.find("h1") or soup.find("title")
    raw_title = title_tag.get_text(strip=True) if title_tag else "untitled"
    clean_title = raw_title.split("- 科学空间")[0].strip()

    # 定位正文区域（兼容常见博客结构，优先匹配文章主体）
    article = (
        soup.select_one("article")
        or soup.select_one(".post-content")
        or soup.select_one(".entry-content")
        or soup.select_one("#post-content")
        or soup.body
    )

    if article is None:
        raise ValueError(f"未能从 {url} 提取到正文内容")

    # 移除正文内部可能混入的干扰模块
    for selector in [
        ".post-donate",
        ".donate",
        ".post-copyright",
        ".copyright",
        ".post-navigation",
        ".share",
        "#comments",
        ".comments",
        "script[src*='adsbygoogle']",
    ]:
        for node in article.select(selector):
            node.decompose()

    # 将相对链接补全为绝对链接，防止离线/本地 file:// 渲染时丢失资源
    for tag, attr in [("img", "src"), ("img", "data-src"), ("a", "href"), ("script", "src"), ("link", "href")]:
        for el in article.find_all(tag):
            val = el.get(attr)
            if val and not val.startswith(("http://", "https://", "data:", "javascript:", "#")):
                el[attr] = urljoin(url, val)
            # 若存在 data-src 懒加载属性，同步到 src
            if tag == "img" and attr == "data-src" and val:
                el["src"] = urljoin(url, val)

    # 保留原页面 head 中的样式与数学公式脚本（如 MathJax）
    head_parts = []
    if soup.head:
        for el in soup.head.find_all(["style", "link", "script"]):
            # 过滤统计与广告脚本，保留样式与公式相关脚本
            src = (el.get("src") or "").lower()
            text = el.get_text() or ""
            if any(k in src for k in ["hm.baidu.com", "google-analytics", "googletagmanager", "adsbygoogle"]):
                continue
            if el.name == "script" and not src and ("_hmt" in text or "gtag" in text):
                continue
            if el.get("href") and not el["href"].startswith(("http://", "https://")):
                el["href"] = urljoin(url, el["href"])
            if src and not src.startswith(("http://", "https://")):
                el["src"] = urljoin(url, src)
            head_parts.append(str(el))

    print_css = """
    <style>
      body {
        max-width: 820px;
        margin: 0 auto;
        padding: 24px 28px;
        font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
        line-height: 1.75;
        color: #1a1a1a;
        background: #ffffff;
      }
      h1.doc-title {
        font-size: 22px;
        line-height: 1.4;
        margin-bottom: 18px;
        padding-bottom: 10px;
        border-bottom: 1px solid #e5e7eb;
      }
      img {
        max-width: 100%;
        height: auto;
        display: block;
        margin: 14px auto;
        break-inside: avoid;
        page-break-inside: avoid;
      }
      pre, blockquote, table, .MathJax_Display, mjx-container {
        break-inside: avoid;
        page-break-inside: avoid;
      }
      pre {
        white-space: pre-wrap;
        word-break: break-word;
        background: #f6f8fa;
        padding: 12px;
        border-radius: 6px;
      }
      h1, h2, h3, h4 {
        break-after: avoid;
        page-break-after: avoid;
      }
    </style>
    """

    full_html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>{clean_title}</title>
  {"".join(head_parts)}
  {print_css}
</head>
<body>
  <h1 class="doc-title">{clean_title}</h1>
  <div class="article-body">
    {article.decode_contents()}
  </div>
</body>
</html>
"""
    return clean_title, full_html


def html_to_pdf_with_playwright(page, html_content: str, output_pdf_path: str) -> None:
    """使用已打开的 Playwright Page 渲染 HTML 并导出 PDF"""
    page.set_content(html_content, wait_until="domcontentloaded", timeout=30000)

    # 等待网络请求趋于稳定（加载公式脚本与图片）
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass

    # 触发滚动，确保懒加载元素与动态公式排版完成
    page.evaluate(
        """async () => {
            const delay = ms => new Promise(res => setTimeout(res, ms));
            for (let y = 0; y < document.body.scrollHeight; y += 600) {
                window.scrollTo(0, y);
                await delay(80);
            }
            window.scrollTo(0, 0);
            if (window.MathJax && window.MathJax.typesetPromise) {
                await window.MathJax.typesetPromise();
            }
            await delay(500);
        }"""
    )

    page.pdf(
        path=output_pdf_path,
        format="A4",
        print_background=True,
        margin={"top": "18mm", "bottom": "18mm", "left": "16mm", "right": "16mm"},
    )


def merge_pdfs_with_bookmarks(pdf_items: list[tuple[str, str]], merged_path: str) -> None:
    """按顺序合并多个 PDF 并添加书签"""
    writer = PdfWriter()
    for title, pdf_path in pdf_items:
        start_page = len(writer.pages)
        writer.append(pdf_path)
        writer.add_outline_item(title, start_page)

    with open(merged_path, "wb") as f:
        writer.write(f)


def export_series(urls: list[str], work_dir: str = "./ddpm_series_pdf", merged_name: str = "生成扩散模型漫谈_合集.pdf") -> str:
    os.makedirs(work_dir, exist_ok=True)
    generated: list[tuple[str, str]] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        for idx, url in enumerate(urls, start=1):
            print(f"[{idx}/{len(urls)}] 正在处理: {url}")
            title, clean_html = build_clean_html(url)
            safe_title = sanitize_filename(title)
            single_pdf = os.path.join(work_dir, f"{idx:02d}_{safe_title}.pdf")
            html_to_pdf_with_playwright(page, clean_html, single_pdf)
            generated.append((f"{idx:02d}. {title}", single_pdf))
            print(f"    -> 已生成: {single_pdf}")
            time.sleep(1)  # 礼貌性间隔，避免高频请求

        browser.close()

    merged_pdf_path = os.path.join(work_dir, merged_name)
    merge_pdfs_with_bookmarks(generated, merged_pdf_path)
    print(f"\n合并完成，总书签数: {len(generated)}，输出文件: {merged_pdf_path}")
    return merged_pdf_path


if __name__ == "__main__":
    # 示例：填入你想学习的系列文章链接（按阅读顺序排列）
    target_urls = [
        "https://spaces.ac.cn/archives/9119",
    ]
    export_series(target_urls)
```

### 四、 常见坑点与微调建议

1. **公式未渲染完就导出**：部分页面公式由异步脚本渲染。脚本里已经加入了 `networkidle` 等待、滚动触发以及 `MathJax.typesetPromise()` 调用；如果某篇公式特别多，可把末尾 `delay(500)` 调大到 `1200` 毫秒。
2. **选择器适配**：不同时期的博客模板类名可能略有差异。如果某篇文章提取出的正文偏少或带了多余区块，可以先打印 `article` 的结构或把 `article` 替换为更精确的 CSS 选择器。
3. **控制抓取节奏**：批量抓取多篇文章时，保持 `time.sleep(1)` 甚至 `1.5` 秒的间隔，既对源站友好，也能降低偶发超时概率。

### 五、 结合扩散模型理论学习的阅读建议

把系列文章归档成带书签的 PDF 后，建议按“概念直觉 → 离散步推导 → 连续时间/流视角”的节奏推进：

- 先精读首篇这类偏直觉建模的文章（如“拆楼与建楼”类比），把前向加噪与逆向去噪的随机变量关系、方差消元与损失函数化简亲手推一遍，不跳步。
- 后续涉及得分匹配、SDE/ODE 概率流以及 Flow Matching 时，对照推导每一步的**条件分布假设**和**参数化目标**（预测噪声 $\epsilon$、预测 $x_0$ 还是预测速度场/漂移项），这样看推导会顺畅很多。