# -*- coding: utf-8 -*-
"""
Lilian Weng 博客爬虫（https://lilianweng.github.io/）

功能：
1. 从 /archives/ 页一次性抓取全部文章列表（该站无列表分页，archives 一页列全所有文章），
   提取元数据：标题 / 链接 / 日期 / 阅读时长 / 作者。
2. 逐篇抓取文章详情页，提取正文（div.post-content），
   相对路径图片/链接自动转为绝对地址（本地打开不裂图）。
3. 增量可重跑：按 slug 扫描磁盘是否已有正文，已存在即跳过。

输出目录结构（相对本脚本所在目录）：
  output/
    index.json                          # 全量元数据索引（archives 页顺序 = 时间倒序）
    articles/<年>/<月>/<slug>/meta.json # 单篇元数据
    articles/<年>/<月>/<slug>/content.html # 自包含 HTML（内嵌基础 CSS，本地双击可读）
  本站无分类字段，故不建分类目录；英文日期规范化为 ISO 后切年/月，无日期进 _无日期/。

用法：
  全量抓取:   python crawl_lilianweng_posts.py
  限制篇数:   python crawl_lilianweng_posts.py 5
  强制重抓:   python crawl_lilianweng_posts.py refresh
"""

import json
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# ---------- 配置 ----------
ARCHIVES_URL = "https://lilianweng.github.io/archives/"  # 必须带尾部斜杠，否则 301
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
DELAY = 0.4
TIMEOUT = 30
RETRIES = 3
NO_DATE_DIR = "_无日期"

SCRIPT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = SCRIPT_DIR / "output"
ARTICLES_DIR = OUTPUT_DIR / "articles"
INDEX_PATH = OUTPUT_DIR / "index.json"

# 与 langchain-blog 相同的自包含文档模板：本地双击可读；解析不受影响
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


def normalize_date(raw):
    """'July 4, 2026' / ISO -> YYYY-MM-DD；失败返回 ''。"""
    if not raw:
        return ""
    raw = raw.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return raw
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def date_path(date_text):
    """把规范化日期切成 Path(年/月)；空进 _无日期。"""
    iso = normalize_date(date_text)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", iso):
        return Path(iso[:4]) / iso[5:7]
    return Path(NO_DATE_DIR)


def article_dir(art):
    """按年/月算出该文章的落盘目录。"""
    return ARTICLES_DIR / date_path(art.get("date", "")) / art["slug"]


def scan_disk():
    """扫描磁盘，返回 (已有正文的 slug 集合小写, slug->meta 路径列表)。"""
    slugs, metas = set(), {}
    for content in ARTICLES_DIR.rglob("content.html"):
        slugs.add(content.parent.name.lower())
    for meta_path in ARTICLES_DIR.rglob("meta.json"):
        metas.setdefault(meta_path.parent.name.lower(), []).append(meta_path)
    return slugs, metas


def remove_stale_copies(slug, keep_dir):
    """refresh 时删除该 slug 不在新目录里的旧副本。"""
    keep = str(keep_dir.resolve())
    stale = [p.parent for p in ARTICLES_DIR.rglob("content.html")
             if p.parent.name.lower() == slug.lower()
             and str(p.parent.resolve()) != keep]
    for folder in stale:
        shutil.rmtree(folder)
    if stale:
        print(f"  [info] {slug}: 清理 {len(stale)} 个旧目录副本")


def parse_archives(html):
    """解析 archives 页，返回全部文章元数据（页面顺序 = 时间倒序）。"""
    soup = BeautifulSoup(html, "html.parser")
    articles = []
    for entry in soup.select("div.archive-entry"):
        a = entry.select_one("a[href]")
        if not a:
            continue
        url = urljoin("https://lilianweng.github.io/", a["href"])
        slug = url.rstrip("/").split("/")[-1]
        title_el = entry.select_one(".archive-entry-title")
        meta_el = entry.select_one(".archive-meta")
        date, read_min, author = "", "", ""
        if meta_el:
            meta = meta_el.get_text(" ", strip=True)
            for part in meta.split("|"):
                part = part.strip()
                if part.lower().startswith("date:"):
                    date = part.split(":", 1)[1].strip()
                elif "reading time" in part.lower():
                    read_min = part.split(":", 1)[1].strip().replace("min", "").strip()
                elif part.lower().startswith("author:"):
                    author = part.split(":", 1)[1].strip()
        articles.append({
            "slug": slug,
            "url": url,
            "title": title_el.get_text(" ", strip=True) if title_el else "",
            "date": normalize_date(date),
            "read_time_min": read_min,
            "author": author,
        })
    return articles


def crawl_listing():
    """archives 页一次抓全列表。返回文章元数据列表。"""
    html = http_get(ARCHIVES_URL)
    articles = parse_archives(html)
    print(f"  archives 页: 共 {len(articles)} 篇")
    return articles


def extract_article_content(html, page_url):
    """提取正文（div.post-content），并把相对路径图片/链接转为绝对地址。"""
    soup = BeautifulSoup(html, "html.parser")
    node = soup.select_one("div.post-content")
    if not node:
        node = soup.select_one("article") or soup.select_one("main")
    if not node:
        return ""
    for tag in node.select("img[src], a[href]"):
        attr = "src" if tag.has_attr("src") else "href"
        if not tag[attr].lower().startswith(("http://", "https://", "data:", "#")):
            tag[attr] = urljoin(page_url, tag[attr])
    return str(node)


def fetch_article(art, refresh=False):
    """抓单篇，按年/月写入 meta.json + content.html。返回正文是否成功。"""
    html = http_get(art["url"])
    content = extract_article_content(html, art["url"])
    art_dir = article_dir(art)
    if refresh:
        remove_stale_copies(art["slug"], art_dir)
    art_dir.mkdir(parents=True, exist_ok=True)
    (art_dir / "meta.json").write_text(
        json.dumps(art, ensure_ascii=False, indent=2), encoding="utf-8")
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
    # 用法: crawl_lilianweng_posts.py [limit] [refresh]
    args = sys.argv[1:]
    limit = int(args[0]) if args and args[0].isdigit() else None
    refresh = "refresh" in args
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)

    print("== 第 1 步: 抓取 archives 列表 ==")
    articles = crawl_listing()

    old_index = []
    if INDEX_PATH.exists():
        old_index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    old_slugs = {a["slug"].lower() for a in old_index}
    current_slugs = {a["slug"].lower() for a in articles}
    INDEX_PATH.write_text(
        json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")
    new_slugs = current_slugs - old_slugs
    print(f"列表抓取完成: 共 {len(articles)} 篇, 相比上次新增 {len(new_slugs)} 篇")

    slugs_on_disk, _ = scan_disk()
    todo = [a for a in articles
            if refresh or a["slug"].lower() not in slugs_on_disk]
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
        if i % 10 == 0 or i == len(todo):
            print(f"  进度 {i}/{len(todo)} (成功 {ok}, 空正文 {empty}, 失败 {len(failed)})")

    print("== 完成 ==")
    print(f"总文章数: {len(articles)} | 本次新增列表条目: {len(new_slugs)}")
    print(f"本次抓正文: 成功 {ok} + 空正文 {empty} + 失败 {len(failed)}")
    if failed:
        print("失败清单: " + ", ".join(failed))


if __name__ == "__main__":
    main()
