# -*- coding: utf-8 -*-
"""
claude.dev Blog 文章爬虫（https://claude.dev/blog/<slug>/）

覆盖范围与列表来源（2026-12-20 实测站点结构）：
1. 全量文章清单来自 https://claude.dev/sitemap.xml，正则只保留
   https://claude.dev/blog/<slug>/，实测 24 篇；每个 <url> 带 <lastmod>（ISO 日期）。
2. 列表页 /blog + /page/2/ + /page/3/ 共 24 篇，但第 3 页混入视频卡片，
   所以不靠翻页取清单，只用 sitemap。
3. 每篇文章都有官方 Markdown 源：https://claude.dev/blog/<slug>.md，
   头部是 '# 标题' + description + '- Author:' / '- Published:' / '- URL:'，
   第 8 行是 '---'，其下是完整正文（含表格/代码块/链接）。正文用 .md 源，
   比其他站的 HTML DOM 解析更稳定。
4. 分类（CATEGORY / JSON-LD articleSection）、阅读时长来自 HTML 详情页；
   该站分类是单值（Playbooks / Agents 等），但沿用多分类副本约定以备将来。

元数据提取：
- title：md 首行 '# ' -> JSON-LD headline -> <h1> -> slug
- date：md '- Published:' -> sitemap <lastmod> -> meta[article:published_time]
        统一校验成 YYYY-MM-DD；非法进 _无日期/
- category：HTML div.meta 里 CATEGORY 的值（或 JSON-LD articleSection）
- author：md '- Author:'（去掉括号里的职称）-> JSON-LD author.name
- description：md 第 3 行 -> meta[og:description] -> JSON-LD description
- reading_time_min：HTML #mTime 里的数字

输出目录结构（相对本脚本所在目录）：
  output/
    index.json                                      # 全量索引，24 条唯一文章
    articles/<分类>/<年>/<月>/<slug>/meta.json      # 单篇元数据
    articles/<分类>/<年>/<月>/<slug>/content.html   # .md 正文转成的自包含 HTML
  多分类文章在每个分类目录下各存一份完整副本；无分类进 _未分类/；
  无日期进 _无日期/。同一篇只请求 .md + 详情页各一次，落盘时复制到所有分类目录。

增量可重跑：按 slug 扫描磁盘上是否已有 content.html，存在即跳过（不依赖
分类目录路径，因为分类要请求详情页才知道）。refresh 会先清理旧副本再写入。

用法：
  全量抓取:   python crawl_claude_dev_blog.py
  限制篇数:   python crawl_claude_dev_blog.py 5
  强制重抓:   python crawl_claude_dev_blog.py refresh
"""

import html
import json
import re
import shutil
import sys
import time
from datetime import date, datetime
from pathlib import Path

import markdown
import requests
from bs4 import BeautifulSoup

try:
    from bs4 import XMLParsedAsHTMLWarning
    import warnings
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
except ImportError:
    pass

# ---------- 配置 ----------
BASE = "https://claude.dev"
SITEMAP_URL = f"{BASE}/sitemap.xml"
ARTICLE_URL_RE = re.compile(r"^https://claude\.dev/blog/[^/]+/?$")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
DELAY = 0.4
TIMEOUT = 30
RETRIES = 3
NO_CATEGORY_DIR = "_未分类"
NO_DATE_DIR = "_无日期"

SCRIPT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = SCRIPT_DIR / "output"
ARTICLES_DIR = OUTPUT_DIR / "articles"
INDEX_PATH = OUTPUT_DIR / "index.json"

STANDALONE_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
<style>
 body { max-width: 800px; margin: 40px auto; padding: 0 16px; font: 16px/1.7 -apple-system, "Segoe UI", sans-serif; color: #222; }
 img { max-width: 100%; height: auto; }
 table { border-collapse: collapse; width: 100%; margin: 16px 0; }
 th, td { border: 1px solid #999; padding: 6px 10px; text-align: left; vertical-align: top; }
 th { background: #f2f2f2; }
 pre { background: #f6f8fa; padding: 12px; overflow-x: auto; border-radius: 6px; }
 code { font-family: Consolas, monospace; background: #f0f0f0; padding: 1px 4px; border-radius: 3px; }
 pre code { background: none; padding: 0; }
 h1, h2, h3 { line-height: 1.3; }
 blockquote { border-left: 4px solid #ccc; margin: 0; padding-left: 16px; color: #555; }
</style>
</head>
<body>
__CONTENT__
</body>
</html>
"""


def http_get(url):
    """带重试的 GET，返回按 UTF-8 解码的 text；彻底失败抛异常。

    该站响应未声明 charset，requests 默认按 ISO-8859-1 解出 'Hereâs' 这种乱码，
    所以这里一律用 content.decode('utf-8')。
    """
    last_err = None
    for attempt in range(1, RETRIES + 1):
        try:
            resp = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
            resp.raise_for_status()
            return resp.content.decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            print(f"  [warn] 第 {attempt}/{RETRIES} 次请求失败: {url} -> {exc}")
            time.sleep(DELAY * attempt)
    raise RuntimeError(f"请求彻底失败: {url} -> {last_err}")


def safe_dirname(name):
    """把分类名转成安全的目录名（去掉 Windows 非法字符和首尾空格/点）。"""
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", name).strip()
    return cleaned.rstrip(".") or NO_CATEGORY_DIR


def split_categories(category_text):
    """'Playbooks, Agents' -> ['Playbooks', 'Agents']；空值进 _未分类/。"""
    parts = [p.strip() for p in (category_text or "").split(",")]
    parts = [p for p in parts if p]
    return parts or [NO_CATEGORY_DIR]


def article_dirs(art):
    """按分类和日期算出该文章的所有落盘目录（每个分类一份完整副本）。"""
    raw_date = art.get("date", "")
    date_path = Path(raw_date[:4]) / raw_date[5:7] if re.fullmatch(
        r"\d{4}-\d{2}-\d{2}", raw_date) else Path(NO_DATE_DIR)
    return [ARTICLES_DIR / safe_dirname(cat) / date_path / art["slug"]
            for cat in split_categories(art.get("category", ""))]


def scan_disk():
    """扫描磁盘，返回 (已有正文的 slug 集合小写, slug->meta 路径列表)。"""
    slugs, metas = set(), {}
    for content in ARTICLES_DIR.rglob("content.html"):
        slugs.add(content.parent.name.lower())
    for meta_path in ARTICLES_DIR.rglob("meta.json"):
        metas.setdefault(meta_path.parent.name.lower(), []).append(meta_path)
    return slugs, metas


def remove_stale_copies(slug, keep_dirs):
    """refresh 时删除该 slug 不在新目录集合里的旧副本。"""
    keep = {str(d.resolve()) for d in keep_dirs}
    stale = [p.parent for p in ARTICLES_DIR.rglob("content.html")
             if p.parent.name.lower() == slug.lower()
             and str(p.parent.resolve()) not in keep]
    for folder in stale:
        shutil.rmtree(folder)
    if stale:
        print(f"  [info] {slug}: 清理 {len(stale)} 个旧目录副本")


def crawl_listing():
    """从 sitemap.xml 取全量 /blog/<slug>，按 slug 去重，date 取 lastmod。"""
    xml = http_get(SITEMAP_URL)
    soup = BeautifulSoup(xml, "html.parser")
    articles, seen = [], set()
    for url_el in soup.find_all("loc"):
        url = url_el.get_text(strip=True)
        if not ARTICLE_URL_RE.match(url):
            continue
        clean_url = url.rstrip("/")
        slug = clean_url.rsplit("/", 1)[-1]
        if not slug or slug in seen:
            continue
        seen.add(slug)
        # lastmod 与 <loc> 同属一个 <url> 块
        block = url_el.parent
        mod_el = block.find("lastmod") if block else None
        lastmod = mod_el.get_text(strip=True) if mod_el else ""
        articles.append({
            "slug": slug,
            "url": clean_url,
            "title": "",
            "date": normalize_date(lastmod),
            "category": "",
            "author": "",
            "description": "",
            "reading_time_min": 0,
        })
    print(f" sitemap 文章: {len(articles)} 篇")
    return articles


def normalize_date(raw):
    """把 ISO 日期或 'December 17, 2026' 规范化成 YYYY-MM-DD，失败返回 ''。"""
    if not raw:
        return ""
    raw = raw.strip()
    try:
        return date.fromisoformat(raw[:10]).isoformat()
    except ValueError:
        pass
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def parse_md(md_text):
    """解析官方 .md 源：头部元数据 + '---' 之后的正文。"""
    lines = md_text.splitlines()
    info = {"title": "", "description": "", "author": "", "date": "", "url": ""}
    body_start = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped == "---":
            body_start = i + 1
            break
        if i == 0 and stripped.startswith("# "):
            info["title"] = stripped[2:].strip()
        elif stripped.startswith("- Author:"):
            info["author"] = stripped[len("- Author:"):].strip()
        elif stripped.startswith("- Published:"):
            info["date"] = normalize_date(stripped[len("- Published:"):].strip())
        elif stripped.startswith("- URL:"):
            info["url"] = stripped[len("- URL:"):].strip().strip("<>")
        elif i == 2 and stripped and not info["description"]:
            info["description"] = stripped
    # 作者去掉括号里的职称：'Lydia Hallie (Member of Technical Staff)' -> 'Lydia Hallie'
    info["author"] = re.sub(r"\s*\([^)]*\)\s*$", "", info["author"]).strip()
    body = "\n".join(lines[body_start:]).strip()
    return info, body


def parse_ld(soup):
    """从 JSON-LD 里取 headline / datePublished / description /
    articleSection / author.name。"""
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.get_text(strip=True))
        except Exception:  # noqa: BLE001
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data
        for node in nodes:
            if isinstance(node, dict) and node.get("@type") == "BlogPosting":
                author = node.get("author", {})
                if isinstance(author, dict):
                    author = author.get("name", "")
                section = node.get("articleSection", "")
                if isinstance(section, list):
                    section = ", ".join(str(x) for x in section)
                return {
                    "headline": node.get("headline", ""),
                    "datePublished": node.get("datePublished", ""),
                    "description": node.get("description", ""),
                    "category": section,
                    "author": author if isinstance(author, str) else "",
                }
    return {}


def parse_detail_meta(html_text):
    """从详情页 HTML 取分类和阅读时长（md 源里没有这两项）。"""
    soup = BeautifulSoup(html_text, "html.parser")
    ld = parse_ld(soup)
    category = ld.get("category", "")
    cat_el = soup.select_one("#mCat")
    if cat_el and cat_el.get_text(strip=True):
        category = cat_el.get_text(" ", strip=True)
    reading = 0
    time_el = soup.select_one("#mTime")
    if time_el:
        m = re.search(r"\d+", time_el.get_text(" ", strip=True))
        if m:
            reading = int(m.group())
    if not ld.get("headline"):
        h1 = soup.select_one("h1")
        ld["headline"] = h1.get_text(" ", strip=True) if h1 else ""
    og = soup.select_one('meta[property="og:description"]')
    if og and og.get("content"):
        ld["description"] = og["content"]
    meta_time = soup.select_one('meta[property="article:published_time"]')
    if meta_time and meta_time.get("content"):
        ld["datePublished"] = meta_time.get("content")
    ld["category"] = category
    ld["reading_time_min"] = reading
    return ld


def fetch_article(art, refresh=False):
    """抓单篇（.md + 详情页各一次），解析后按分类/日期写入所有副本目录。"""
    md_text = http_get(f"{BASE}/blog/{art['slug']}.md")
    md_info, md_body = parse_md(md_text)
    detail = parse_detail_meta(http_get(art["url"]))

    art["title"] = md_info["title"] or detail.get("headline") or art["slug"]
    art["description"] = md_info["description"] or detail.get("description", "")
    art["author"] = md_info["author"] or detail.get("author", "")
    art["date"] = (md_info["date"] or normalize_date(detail.get("datePublished", ""))
                   or art.get("date", ""))
    art["category"] = detail.get("category", "")
    art["reading_time_min"] = detail.get("reading_time_min", 0)

    # Markdown 正文 -> HTML（tables / fenced_code / toc 扩展）
    body_html = markdown.markdown(
        md_body, extensions=["tables", "fenced_code", "toc"])
    page = (STANDALONE_TEMPLATE
            .replace("__TITLE__", html.escape(art["title"]))
            .replace("__CONTENT__", body_html))
    meta_text = json.dumps(art, ensure_ascii=False, indent=2)
    dirs = article_dirs(art)
    if refresh:
        remove_stale_copies(art["slug"], dirs)
    for folder in dirs:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "meta.json").write_text(meta_text, encoding="utf-8")
        (folder / "content.html").write_text(page, encoding="utf-8")
    time.sleep(DELAY)
    if not md_body:
        print(f"  [warn] md 正文为空: {art['slug']}（已存空 content.html）")
    return bool(md_body)


def main():
    # 用法: crawl_claude_dev_blog.py [limit] [refresh]
    args = sys.argv[1:]
    limit = int(args[0]) if args and args[0].isdigit() else None
    refresh = "refresh" in args
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)

    print("== 第 1 步: 从 sitemap.xml 取全量文章 ==")
    articles = crawl_listing()
    old_index = []
    if INDEX_PATH.exists():
        old_index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    old_slugs = {a["slug"].lower() for a in old_index}
    current_slugs = {a["slug"].lower() for a in articles}
    INDEX_PATH.write_text(json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")
    new_slugs = current_slugs - old_slugs
    print(f"列表抓取完成: 共 {len(articles)} 篇, 相比上次新增 {len(new_slugs)} 篇")

    slugs_on_disk, metas_on_disk = scan_disk()
    todo = [a for a in articles if refresh or a["slug"].lower() not in slugs_on_disk]
    if limit is not None:
        todo = todo[:limit]
    print(f"== 第 2 步: 抓取正文, 待抓 {len(todo)} 篇 ==")
    ok, empty, failed = 0, 0, []
    for idx, art in enumerate(todo, 1):
        try:
            if fetch_article(art, refresh):
                ok += 1
            else:
                empty += 1
        except Exception as exc:  # noqa: BLE001
            failed.append(art["slug"])
            print(f"  [error] {art['slug']}: {exc}")
        if idx % 10 == 0 or idx == len(todo):
            print(f" 进度 {idx}/{len(todo)} (成功 {ok}, 空正文 {empty}, 失败 {len(failed)})")

    print("== 完成 ==")
    # 磁盘上的 meta（可能有多份副本）同步进 index.json，按 slug 去重
    _, metas_on_disk = scan_disk()
    for art in articles:
        paths = metas_on_disk.get(art["slug"].lower())
        if not paths:
            continue
        meta = json.loads(paths[0].read_text(encoding="utf-8"))
        for key in ("title", "date", "category", "author", "description", "reading_time_min"):
            if not art.get(key) and meta.get(key):
                art[key] = meta[key]
    # 站点撤下/改版后不再出现在列表里的历史文章仍留在磁盘上，补进 index
    listed = {a["slug"].lower(): a for a in articles}
    for slug_key, paths in metas_on_disk.items():
        if slug_key not in listed:
            articles.append(json.loads(paths[0].read_text(encoding="utf-8")))
    INDEX_PATH.write_text(json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")
    n_copies = sum(1 for _ in ARTICLES_DIR.rglob("content.html"))
    print(f"总文章数: {len(articles)} | 磁盘正文副本数: {n_copies} | 本次新增列表条目: {len(new_slugs)}")
    print(f"本次抓正文: 成功 {ok} + 空正文 {empty} + 失败 {len(failed)}")
    if failed:
        print("失败清单: " + ", ".join(failed))


if __name__ == "__main__":
    main()
