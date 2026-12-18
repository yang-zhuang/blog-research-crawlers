# -*- coding: utf-8 -*-
"""
felixrieseberg.com 博客爬虫（https://felixrieseberg.com/）

站点机制（2026-10-16 实测）：
1. Ghost 6.71 博客，全站服务端渲染，普通 requests + UA 即 HTTP 200，
   无 403 挑战、无 JS 动态加载、无分页。
2. 全站文章索引 = Ghost 标准 sitemap：https://felixrieseberg.com/sitemap-posts.xml，
   一页列全所有文章 URL（实测 42 篇）。
3. 文章页结构全站统一（新旧文章同一主题）：
   - 元数据在 <header class="phead">：标题 h1、日期 time[datetime]、
     主题 span.bm-tag、阅读时长 dd.rtm
   - 正文在 <div class="content gh-content">（Ghost 标准容器）
4. 站点无数学公式（未用 MathJax/KaTeX），无需嵌公式渲染脚本。

功能：
1. 从 sitemap-posts.xml 抓取全部文章 URL 列表。
2. 逐篇抓取文章详情页，提取元数据与正文（div.gh-content），
   相对路径图片/链接自动转为绝对地址（本地打开不裂图）。
3. 增量可重跑：按 slug 扫描磁盘是否已有正文，已存在即跳过。

输出目录结构（相对本脚本所在目录）：
  output/
    index.json                          # 全量元数据索引（sitemap 顺序 = 时间倒序）
    articles/<年>/<月>/<slug>/meta.json # 单篇元数据
    articles/<年>/<月>/<slug>/content.html # 自包含 HTML（内嵌基础 CSS，本地双击可读）
  tags 不建目录（本站 42 篇有 45 个 tag，按 tag 分目录会碎），仍留在 meta 里。
  无日期进 _无日期/。

用法：
  全量抓取:   python crawl_felixrieseberg_blog.py
  限制篇数:   python crawl_felixrieseberg_blog.py 5
  强制重抓:   python crawl_felixrieseberg_blog.py refresh
"""

import json
import re
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# ---------- 配置 ----------
SITEMAP_POSTS_URL = "https://felixrieseberg.com/sitemap-posts.xml"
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

# 与其他站点相同的自包含文档模板：本地双击可读；解析不受影响。
# 本站无数学公式，故不嵌 MathJax。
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
 figure { margin: 16px 0; }
 figcaption { font-size: 14px; color: #666; text-align: center; }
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


def date_path(date_text):
    """把 meta 日期转成 Path(年/月)；非 ISO 或空进 _无日期。"""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_text or ""):
        return Path(date_text[:4]) / date_text[5:7]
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


def crawl_sitemap():
    """抓 sitemap-posts.xml，返回全部文章 URL（时间倒序）。"""
    xml = http_get(SITEMAP_POSTS_URL)
    urls = re.findall(r"<loc>([^<]+)</loc>", xml)
    urls = [u.strip() for u in urls if u.strip()]
    print(f"  sitemap-posts.xml: 共 {len(urls)} 篇")
    return urls


def extract_article(html, page_url):
    """提取元数据与正文。正文取 div.gh-content（Ghost 标准容器），
    相对路径图片/链接转为绝对地址。返回 (meta_dict, content_html)。"""
    soup = BeautifulSoup(html, "html.parser")
    slug = page_url.rstrip("/").split("/")[-1]

    # 元数据：header.phead
    title, date, read_min, tags = "", "", "", []
    head = soup.select_one("header.phead")
    if head:
        h1 = head.select_one("h1")
        if h1:
            title = h1.get_text(" ", strip=True)
        t = head.select_one("time[datetime]")
        if t:
            date = t["datetime"]
        rt = head.select_one("dd.rtm")
        if rt:
            read_min = rt.get_text(" ", strip=True).replace("min", "").strip()
        tags = list(dict.fromkeys(  # eyebrow 与 meta 区会重复出现同一主题，去重保序
            s.get_text(" ", strip=True) for s in head.select("span.bm-tag")))

    # 正文：div.gh-content；老主题兜底 article
    node = soup.select_one("div.gh-content") or soup.select_one("article")
    content = ""
    if node:
        for tag in node.select("img[src], a[href]"):
            attr = "src" if tag.has_attr("src") else "href"
            if not tag[attr].lower().startswith(("http://", "https://", "data:", "#")):
                tag[attr] = urljoin(page_url, tag[attr])
        content = str(node)

    meta = {
        "slug": slug,
        "url": page_url,
        "title": title,
        "date": date,
        "read_time_min": read_min,
        "tags": tags,
    }
    return meta, content


def fetch_article(url, refresh=False):
    """抓单篇，解析后按年/月写入；返回 True/False 表示正文是否成功。"""
    html = http_get(url)
    meta, content = extract_article(html, url)
    art_dir = article_dir(meta)
    if refresh:
        remove_stale_copies(meta["slug"], art_dir)
    art_dir.mkdir(parents=True, exist_ok=True)
    (art_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    page = (STANDALONE_TEMPLATE
            .replace("__TITLE__", meta["title"])
            .replace("__CONTENT__", content))
    (art_dir / "content.html").write_text(page, encoding="utf-8")
    time.sleep(DELAY)
    if not content:
        print(f"    [warn] 未找到正文容器: {url}（已存空 content.html）")
        return False
    return True


def rebuild_index():
    """遍历磁盘所有 meta.json 重建 index.json（按 slug 去重，日期倒序）。"""
    seen, index = set(), []
    if ARTICLES_DIR.exists():
        for meta_path in sorted(ARTICLES_DIR.rglob("meta.json")):
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            key = data.get("slug", "").lower()
            if key and key not in seen:
                seen.add(key)
                index.append(data)
    # 按日期倒序
    index.sort(key=lambda m: m.get("date", ""), reverse=True)
    INDEX_PATH.write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    return index


def main():
    # 用法: crawl_felixrieseberg_blog.py [limit] [refresh]
    args = sys.argv[1:]
    limit = int(args[0]) if args and args[0].isdigit() else None
    refresh = "refresh" in args
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)

    print("== 第 1 步: 抓取 sitemap 文章列表 ==")
    urls = crawl_sitemap()

    old_index = []
    if INDEX_PATH.exists():
        old_index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    old_slugs = {a["slug"].lower() for a in old_index}
    current_slugs = {u.rstrip("/").split("/")[-1].lower() for u in urls}
    new_slugs = current_slugs - old_slugs
    print(f"列表抓取完成: 共 {len(urls)} 篇, 相比上次新增 {len(new_slugs)} 篇")

    slugs_on_disk, _ = scan_disk()
    todo = [u for u in urls
            if refresh or u.rstrip("/").split("/")[-1].lower() not in slugs_on_disk]
    if limit is not None:
        todo = todo[:limit]
    print(f"== 第 2 步: 抓取正文, 待抓 {len(todo)} 篇 ==")
    ok, empty, failed = 0, 0, []
    for i, url in enumerate(todo, 1):
        slug = url.rstrip("/").split("/")[-1]
        try:
            if fetch_article(url, refresh):
                ok += 1
            else:
                empty += 1
        except Exception as e:  # noqa: BLE001
            failed.append(slug)
            print(f"    [error] {slug}: {e}")
        if i % 10 == 0 or i == len(todo):
            print(f"  进度 {i}/{len(todo)} (成功 {ok}, 空正文 {empty}, 失败 {len(failed)})")

    print("== 第 3 步: 重建 index.json ==")
    index = rebuild_index()
    print(f"index.json: {len(index)} 篇")

    print("== 完成 ==")
    print(f"总文章数: {len(urls)}")
    print(f"本次抓正文: 成功 {ok} + 空正文 {empty} + 失败 {len(failed)}")
    if failed:
        print("失败清单: " + ", ".join(failed))


if __name__ == "__main__":
    main()
