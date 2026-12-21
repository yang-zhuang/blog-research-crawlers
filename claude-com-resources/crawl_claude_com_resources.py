# -*- coding: utf-8 -*-
"""
Claude Resources 文章爬虫（https://claude.com/resources/articles/<slug>）

覆盖范围与列表来源（2026-12-18 实测站点结构）：
1. 全量英文文章清单来自 https://claude.com/sitemap.xml，正则只保留
   https://claude.com/resources/articles/<slug>，实测 323 篇。
   sitemap 条目没有 <lastmod>，标题/日期/分类全部从详情页补齐。
2. 不用 /resources/articles/rss.xml 当清单：实测只有 49 条、<link> 为空、
   且缺少最新文章（如 talk-instead-of-type）。
3. 五个分区页（product-updates / best-practices / perspectives / insights /
   enterprise-announcements）有服务端渲染的 ?page=N 分页，但 sitemap 已覆盖全量，
   因此不爬列表页；分类从详情页侧栏读取。
4. 本期只抓 articles。guides 无 <article>、无 published_time；webinars 是活动页；
   多语言版本是英文副本且 slug 重复，均不纳入。

元数据提取（详情页）：
- title：JSON-LD BlogPosting.headline -> <h1> -> slug
- date：meta[article:published_time] -> JSON-LD datePublished -> 侧栏 Date 显示日期
       日期会做合法性校验，非法时回退到侧栏显示日期（如 October 15, 2026）
- category / product / author：侧栏 li[class*=DetailSidebar][class*=item] 的
       label/value 文本对，value 里是链接时取全部链接文本并以 ", " 连接
- description：meta[og:description] -> JSON-LD description

正文提取：文章页取 article 内唯一的 .w-richtext（实测 15/15 命中）；
没有则退回 <article>，再退回 <main>。相对路径图片/链接转绝对地址。

输出目录结构（相对本脚本所在目录）：
  output/
    index.json                                      # 全量索引，323 条唯一文章
    articles/<分类>/<年>/<月>/<slug>/meta.json      # 单篇元数据
    articles/<分类>/<年>/<月>/<slug>/content.html   # 自包含 HTML（内嵌基础 CSS）
  多分类文章在每个分类目录下各存一份完整副本；无分类进 _未分类/；
  无日期进 _无日期/。同一篇只请求一次网络，落盘时复制到所有分类目录。

增量可重跑：按 slug 扫描磁盘上是否已有 content.html，存在即跳过（不依赖
分类目录路径，因为分类是抓完详情页才知道的）。refresh 会先清理旧副本再写入。

用法：
  全量抓取:   python crawl_claude_com_resources.py
  限制篇数:   python crawl_claude_com_resources.py 5
  强制重抓:   python crawl_claude_com_resources.py refresh
"""

import html
import json
import re
import shutil
import sys
import time
import warnings
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

try:
    from bs4 import XMLParsedAsHTMLWarning
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
except ImportError:
    pass

# ---------- 配置 ----------
BASE = "https://claude.com"
SITEMAP_URL = f"{BASE}/sitemap.xml"
ARTICLE_URL_RE = re.compile(r"^https://claude\.com/resources/articles/[^/]+/?$")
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

SIDEBAR_ITEM_SEL = "[class*=DetailSidebar][class*=item]"
LABEL_KEYS = {"category": "category", "product": "product", "author": "author",
              "date": "date_display"}


def http_get(url):
    """带重试的 GET，返回 text；彻底失败抛异常。"""
    last_err = None
    for attempt in range(1, RETRIES + 1):
        try:
            resp = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
            resp.raise_for_status()
            return resp.text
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
    """'Best practices, Perspectives' -> ['Best practices', 'Perspectives']。"""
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
    """从 sitemap.xml 取全量英文 /resources/articles/<slug>，按 slug 去重。"""
    xml = http_get(SITEMAP_URL)
    soup = BeautifulSoup(xml, "html.parser")
    articles, seen = [], set()
    for loc in soup.find_all("loc"):
        url = loc.get_text(strip=True)
        if not ARTICLE_URL_RE.match(url):
            continue
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        if not slug or slug in seen:
            continue
        seen.add(slug)
        articles.append({
            "slug": slug,
            "url": f"{BASE}/resources/articles/{slug}",
            "title": "",
            "date": "",
            "category": "",
            "product": "",
            "author": "",
            "description": "",
        })
    print(f" sitemap 英文文章: {len(articles)} 篇")
    return articles


def parse_sidebar(soup):
    """读详情页侧栏的 label/value 对，返回 {字段: 文本}。"""
    values = {}
    for item in soup.select(SIDEBAR_ITEM_SEL):
        label_el = item.select_one("[class*=label]")
        value_el = item.select_one("[class*=value]")
        if not label_el or not value_el:
            continue
        label = label_el.get_text(" ", strip=True).lower()
        key = LABEL_KEYS.get(label)
        if not key:
            continue
        links = value_el.select("a[href]")
        if links:
            text = ", ".join(dict.fromkeys(
                a.get_text(" ", strip=True) for a in links if a.get_text(strip=True)))
        else:
            text = value_el.get_text(" ", strip=True)
        values[key] = text
    return values


def parse_ld(soup):
    """从 JSON-LD 里取 BlogPosting 的 headline / datePublished / description。"""
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.get_text(strip=True))
        except Exception:  # noqa: BLE001
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data
        for node in nodes:
            if isinstance(node, dict) and node.get("@type") == "BlogPosting":
                return {
                    "headline": node.get("headline", ""),
                    "datePublished": node.get("datePublished", ""),
                    "description": node.get("description", ""),
                }
    return {}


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


def extract_article_content(soup, page_url):
    """正文优先 article 内 .w-richtext，其次 article，最后 main。"""
    article = soup.select_one("article")
    rich = article.select(".w-richtext") if article else []
    if rich:
        node = max(rich, key=lambda n: len(n.get_text(" ", strip=True)))
    else:
        node = article or soup.select_one("main")
    if not node:
        return ""
    for tag in node.select("img[src], a[href]"):
        attr = "src" if tag.has_attr("src") else "href"
        if not tag[attr].lower().startswith(("http://", "https://", "data:", "#")):
            tag[attr] = urljoin(page_url, tag[attr])
    return str(node)


def fetch_article(art, refresh=False):
    """抓单篇（仅一次网络请求），解析后按分类/日期写入所有副本目录。"""
    html_text = http_get(art["url"])
    soup = BeautifulSoup(html_text, "html.parser")
    sidebar = parse_sidebar(soup)
    ld = parse_ld(soup)

    h1 = soup.select_one("h1")
    art["title"] = (ld.get("headline") or
                    (h1.get_text(" ", strip=True) if h1 else "") or art["slug"])
    art["description"] = ld.get("description") or ""
    og = soup.select_one('meta[property="og:description"]')
    if og and og.get("content"):
        art["description"] = og["content"]

    meta_time = soup.select_one('meta[property="article:published_time"]')
    raw_date = (meta_time.get("content", "") if meta_time else "") or ld.get("datePublished", "")
    art["date"] = normalize_date(raw_date)
    if not art["date"]:
        art["date"] = normalize_date(sidebar.get("date_display", ""))
        if art["date"]:
            print(f"  [info] {art['slug']}: meta 日期无效({raw_date})，已回退侧栏日期")
    for key in ("category", "product", "author"):
        art[key] = sidebar.get(key, "")

    content = extract_article_content(soup, art["url"])
    page = (STANDALONE_TEMPLATE
            .replace("__TITLE__", html.escape(art["title"]))
            .replace("__CONTENT__", content))
    meta_text = json.dumps(art, ensure_ascii=False, indent=2)
    dirs = article_dirs(art)
    if refresh:
        remove_stale_copies(art["slug"], dirs)
    for folder in dirs:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "meta.json").write_text(meta_text, encoding="utf-8")
        (folder / "content.html").write_text(page, encoding="utf-8")
    time.sleep(DELAY)
    if not content:
        print(f"  [warn] 未找到正文容器: {art['url']}（已存空 content.html）")
    return bool(content)


def main():
    # 用法: crawl_claude_com_resources.py [limit] [refresh]
    args = sys.argv[1:]
    limit = int(args[0]) if args and args[0].isdigit() else None
    refresh = "refresh" in args
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)

    print("== 第 1 步: 从 sitemap.xml 取全量英文文章 ==")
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
        if idx % 20 == 0 or idx == len(todo):
            print(f" 进度 {idx}/{len(todo)} (成功 {ok}, 空正文 {empty}, 失败 {len(failed)})")

    print("== 完成 ==")
    # 磁盘上的 meta（可能有多份副本）同步进 index.json，按 slug 去重
    _, metas_on_disk = scan_disk()
    for art in articles:
        paths = metas_on_disk.get(art["slug"].lower())
        if not paths:
            continue
        meta = json.loads(paths[0].read_text(encoding="utf-8"))
        for key in ("title", "date", "category", "product", "author", "description"):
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
