# -*- coding: utf-8 -*-
"""
Anthropic Research 爬虫（https://www.anthropic.com/research）

覆盖范围与列表来源（2026-09-30 实测站点结构）：
1. 首页 FeaturedGrid：主推广位 + side items，/news/、/institute/、/research/ 混排
   （如 "Claude discovers a novel enzyme system" 在 /news/、"Scenarios for our
   Economic Future" 在 /institute/ —— 这些不属于 Publications，但同样抓取，
   meta 里用 section 字段区分：url 以 /research/ 开头 = publication，否则 = featured）。
2. 全量 Publications 来自 **sitemap.xml**（https://www.anthropic.com/sitemap.xml，
   共 161 个 /research/ URL）。首页/团队页静态 HTML 只展示最新 10 条左右
   （更老的在 JS load-more 后面），sitemap 是唯一服务端可取的全量清单。
   sitemap 条目不带日期/分类，抓详情页时从页面 <time> / meta 补齐。

正文提取：详情页取 <article>（/research/ 与 /news/ 都是），没有则取 <main>
（/institute/ 交互页）；相对路径图片/链接转绝对地址。
增量可重跑：正文已存在的文章自动跳过。

输出目录结构（相对本脚本所在目录，与其他子爬虫同一约定）：
  output/
    index.json                   # 全量元数据索引（featured 在前，publications 按团队页顺序）
    articles/<slug>/meta.json    # slug/url/title/date/category/section
    articles/<slug>/content.html # 自包含完整 HTML 文档（内嵌基础 CSS，本地双击可读）

用法：
  全量抓取:   python crawl_anthropic_research.py
  限制篇数:   python crawl_anthropic_research.py 5
  强制重抓:   python crawl_anthropic_research.py refresh
"""

import json
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# ---------- 配置 ----------
RESEARCH_URL = "https://www.anthropic.com/research"
BASE = "https://www.anthropic.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
DELAY = 0.4
TIMEOUT = 30
RETRIES = 3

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
    """带重试的 GET，返回 text；彻底失败抛异常。"""
    last_err = None
    for attempt in range(1, RETRIES + 1):
        try:
            resp = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
            resp.raise_for_status()
            return resp.text
        except Exception as e:  # noqa: BLE001
            last_err = e
            print(f"    [warn] 第 {attempt}/{RETRIES} 次请求失败: {url} -> {e}")
            time.sleep(DELAY * attempt)
    raise RuntimeError(f"请求彻底失败: {url} -> {last_err}")


def parse_home(html):
    """解析 /research 首页，返回 articles（不含团队页链接）。

    首页条目分散在多种 CSS-module 容器（FeaturedGrid / 其他卡片区），
    共同特征是 <a> 内含 <time> 日期 —— 所以不限定容器，全页取含 time 的链接。
    /news/、/institute/ 条目 section=featured，/research/ 条目 section=publication
    （同一解析逻辑，URL 前缀决定 section）。sitemap 会补齐 /research/ 全量。
    """
    soup = BeautifulSoup(html, "html.parser")
    articles, seen = [], set()

    def add(a, title, date, category, section):
        href = a["href"]
        url = urljoin(BASE, href)
        slug = url.rstrip("/").split("/")[-1]
        if not slug or slug in seen:
            return
        seen.add(slug)
        articles.append({
            "slug": slug,
            "url": url,
            "title": title.strip(),
            "date": date.strip(),
            "category": category.strip(),
            "section": section,
        })

    for a in soup.select("a[href]"):
        if not a.find("time") or "/research/team/" in a["href"]:
            continue
        time_el = a.select_one("time")
        date = time_el.get_text(" ", strip=True) if time_el else ""
        cat_el = a.select_one("span.caption") or a.select_one("span[class*=subject]")
        category = cat_el.get_text(" ", strip=True) if cat_el else ""
        head = a.select_one("h2") or a.select_one("h3") or a.select_one("h4")
        title = head.get_text(" ", strip=True) if head else a.get_text(" ", strip=True)
        section = "publication" if "/research/" in a["href"] else "featured"
        add(a, title, date, category, section)

    # 第二遍：/news/、/institute/ 条目日期可能渲染在 <a> 外面（无 time），
    # 只要带标题（h2/h3/h4）就收入 featured，日期由详情页补齐
    for a in soup.select("a[href]"):
        href = a["href"]
        if ("/news/" not in href and "/institute/" not in href) or a.find("time"):
            continue
        head = a.select_one("h2") or a.select_one("h3") or a.select_one("h4")
        if not head:
            continue
        add(a, head.get_text(" ", strip=True), "", "", "featured")

    return articles


def crawl_listing():
    """首页（featured + 最新条目）+ sitemap 全量 /research/ URL，按 slug 去重合并。"""
    home_html = http_get(RESEARCH_URL)
    home_articles = parse_home(home_html)
    all_articles, seen = [], set()
    for art in home_articles:
        if art["slug"] not in seen:
            seen.add(art["slug"])
            all_articles.append(art)
    n_featured = sum(1 for a in all_articles if a["section"] == "featured")
    print(f"  首页: {len(home_articles)} 条 (featured {n_featured})")

    sitemap = http_get(f"{BASE}/sitemap.xml")
    soup = BeautifulSoup(sitemap, "html.parser")
    new_from_sitemap = 0
    for loc in soup.find_all("loc"):
        url = loc.get_text(strip=True)
        if not url.startswith(f"{BASE}/research/") or "/research/team/" in url:
            continue
        slug = url.rstrip("/").split("/")[-1]
        if not slug or slug in seen:
            continue
        seen.add(slug)
        all_articles.append({
            "slug": slug,
            "url": url,
            "title": slug.replace("-", " "),  # 占位，抓详情页时用 h1 覆盖
            "date": "",
            "category": "",
            "section": "publication",
        })
        new_from_sitemap += 1
    print(f"  sitemap: /research/ URL 新增 {new_from_sitemap} 条")
    print(f"  合计 {len(all_articles)} 条 (featured {sum(1 for a in all_articles if a['section']=='featured')}, "
          f"publication {sum(1 for a in all_articles if a['section']=='publication')})")
    return all_articles


def extract_article_content(html, page_url):
    """提取正文：优先 <article>（/research/ 与 /news/），兜底 <main>（/institute/ 交互页）。"""
    soup = BeautifulSoup(html, "html.parser")
    node = soup.select_one("article") or soup.select_one("main")
    if not node:
        return ""
    for tag in node.select("img[src], a[href]"):
        attr = "src" if tag.has_attr("src") else "href"
        if not tag[attr].lower().startswith(("http://", "https://", "data:", "#")):
            tag[attr] = urljoin(page_url, tag[attr])
    return str(node)


def fetch_article(art, refresh=False):
    """抓单篇文章，落盘 meta.json + content.html。返回 True/False 表示正文是否成功。"""
    art_dir = ARTICLES_DIR / art["slug"]
    art_dir.mkdir(parents=True, exist_ok=True)
    if not refresh and (art_dir / "content.html").exists():
        return True  # 已有正文，增量跳过
    html = http_get(art["url"])
    soup = BeautifulSoup(html, "html.parser")
    # sitemap 条目缺标题/日期，从详情页补齐
    if not art.get("date"):
        time_el = soup.select_one("time")
        meta_time = soup.select_one('meta[property="article:published_time"]')
        if time_el:
            art["date"] = time_el.get_text(" ", strip=True)
        elif meta_time:
            art["date"] = meta_time.get("content", "")[:10]
    if not art.get("category"):
        cat = (soup.select_one("span.caption")
               or soup.select_one("span[class*=subject]")
               or soup.select_one("div[class*=subjects]"))
        if cat:
            # div[class*=subjects] 可能并列多个团队，合并为逗号分隔
            cats = [s.get_text(" ", strip=True) for s in cat.select("div, span") if s.get_text(strip=True)]
            art["category"] = ", ".join(cats) if cats else cat.get_text(" ", strip=True)
    h1 = soup.select_one("h1")
    if h1 and (not art["title"] or art["title"] == art["slug"].replace("-", " ")):
        art["title"] = h1.get_text(" ", strip=True)
    (art_dir / "meta.json").write_text(
        json.dumps(art, ensure_ascii=False, indent=2), encoding="utf-8")
    content = extract_article_content(html, art["url"])
    page = (STANDALONE_TEMPLATE
            .replace("__TITLE__", art["title"])
            .replace("__CONTENT__", content))
    (art_dir / "content.html").write_text(page, encoding="utf-8")
    time.sleep(DELAY)
    if not content:
        print(f"    [warn] 未找到正文容器: {art['url']}（已存空 content.html）")
        return False
    return True


def main():
    # 用法: crawl_anthropic_research.py [limit] [refresh]
    args = sys.argv[1:]
    limit = int(args[0]) if args and args[0].isdigit() else None
    refresh = "refresh" in args
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)

    print("== 第 1 步: 抓取 /research 首页 + 团队页列表 ==")
    articles = crawl_listing()

    old_index = []
    if INDEX_PATH.exists():
        old_index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    old_slugs = {a["slug"] for a in old_index}
    current_slugs = {a["slug"] for a in articles}
    INDEX_PATH.write_text(
        json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")
    new_slugs = current_slugs - old_slugs
    print(f"列表抓取完成: 共 {len(articles)} 篇, 相比上次新增 {len(new_slugs)} 篇")

    todo = [a for a in articles
            if refresh or not (ARTICLES_DIR / a["slug"] / "content.html").exists()]
    if limit is not None:
        todo = todo[:limit]
    print(f"== 第 2 步: 抓取正文, 待抓 {len(todo)} 篇 ==")
    ok, empty, failed = 0, 0, []
    for i, art in enumerate(todo, 1):
        try:
            if fetch_article(art, refresh):
                ok += 1
            else:
                empty += 1
        except Exception as e:  # noqa: BLE001
            failed.append(art["slug"])
            print(f"    [error] {art['slug']}: {e}")
        if i % 20 == 0 or i == len(todo):
            print(f"  进度 {i}/{len(todo)} (成功 {ok}, 空正文 {empty}, 失败 {len(failed)})")

    print("== 完成 ==")
    # 回填：详情页补齐的 title/date/category 同步进 index.json
    for art in articles:
        mp = ARTICLES_DIR / art["slug"] / "meta.json"
        if mp.exists():
            m = json.loads(mp.read_text(encoding="utf-8"))
            for k in ("title", "date", "category"):
                if not art.get(k) and m.get(k):
                    art[k] = m[k]
    # 站点撤下/改版后不再出现在列表里的历史文章仍留在磁盘上，
    # 补进 index，保证索引与 articles/ 全量一致；同时统一 slug 大小写。
    listed = {a["slug"].lower(): a for a in articles}
    for mp in sorted(ARTICLES_DIR.glob("*/meta.json")):
        key = mp.parent.name.lower()
        if key in listed:
            listed[key]["slug"] = mp.parent.name
        else:
            articles.append(json.loads(mp.read_text(encoding="utf-8")))
    INDEX_PATH.write_text(
        json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"总文章数: {len(articles)} | 本次新增列表条目: {len(new_slugs)}")
    print(f"本次抓正文: 成功 {ok} + 空正文 {empty} + 失败 {len(failed)}")
    if failed:
        print("失败清单: " + ", ".join(failed))


if __name__ == "__main__":
    main()
