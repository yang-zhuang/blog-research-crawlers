# -*- coding: utf-8 -*-
"""
苏剑林博客（科学空间 https://spaces.ac.cn/）爬虫

按站点的 10 个一级分类分目录存储，再按 年/月 分层；多分类文章每类一份副本。

机制（2026-10-11 实测）：
1. 反爬：首次请求返回 403 并在响应头种 Cookie + JS 自跳转；
   用 requests.Session 时 Cookie 自动留存，同一会话重试一次即 200。
2. 全量清单无 sitemap，靠逐分类翻页：/category/<Slug>/<页码>/（第 1 页不带页码），
   每页 8 篇（div.PostHead：h2>a 标题 + span.submitted 作者/日期/阅读数），翻到空页为止。
3. 文章页不标注自己属于哪个分类，归属靠逐分类列表反查；
   一篇文章可属多个分类（AI 文章常同时挂在 信息时代 和 数学研究），
   主分类 = 固定遍历顺序中第一个命中的分类，meta.categories 记录全部分类。
4. 正文容器：div.Post > div.PostContent；相对路径图片/链接转绝对地址。

输出（相对本脚本所在目录）：
  output/
    index.json                                # 全量元数据索引（含 categories 与主分类）
    articles/README.md                        # 分类说明表（信息时代 = AI/NLP 主阵地等）
    articles/<中文分类>/<年>/<月>/<文章ID>/meta.json
    articles/<中文分类>/<年>/<月>/<文章ID>/content.html  # 自包含 HTML（内嵌基础 CSS）
  多分类文章在每个命中分类目录下各存一份完整副本；无日期进 _无日期/。

用法：
  全量抓取:   python crawl_sujianlin_blog.py
  限制篇数:   python crawl_sujianlin_blog.py 5
  强制重抓:   python crawl_sujianlin_blog.py refresh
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
BASE = "https://spaces.ac.cn"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
DELAY = 0.4
TIMEOUT = 30
RETRIES = 3
MAX_PAGES_PER_CATEGORY = 200  # 防失控上限
NO_DATE_DIR = "_无日期"

# 站点侧栏的分类顺序即固定遍历顺序；目录名 = 中文名去掉 "/"（生活/情感 -> 生活情感）
CATEGORIES = [
    ("千奇百怪", "Everything"),
    ("天文探索", "Astronomy"),
    ("数学研究", "Mathematics"),
    ("物理化学", "Phy-chem"),
    ("信息时代", "Big-Data"),
    ("生物自然", "Biology"),
    ("图片摄影", "Photograph"),
    ("问题百科", "Questions"),
    ("生活情感", "Life-Feeling"),
    ("资源共享", "Resources"),
]

SCRIPT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = SCRIPT_DIR / "output"
ARTICLES_DIR = OUTPUT_DIR / "articles"
INDEX_PATH = OUTPUT_DIR / "index.json"

STANDALONE_TEMPLATE = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
<style>
 body { max-width: 800px; margin: 40px auto; padding: 0 16px; font: 16px/1.8 -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; color: #222; }
 img { max-width: 100%; height: auto; }
 table { border-collapse: collapse; width: 100%; margin: 16px 0; }
 th, td { border: 1px solid #999; padding: 6px 10px; text-align: left; vertical-align: top; }
 th { background: #f2f2f2; }
 pre { background: #f6f8fa; padding: 12px; overflow-x: auto; border-radius: 6px; }
 code { font-family: Consolas, monospace; background: #f0f0f0; padding: 1px 4px; border-radius: 3px; }
 pre code { background: none; padding: 0; }
 h1, h2, h3 { line-height: 1.3; }
 blockquote { border-left: 4px solid #ccc; margin: 0; padding-left: 16px; color: #555; }
 mjx-container { overflow-x: auto; max-width: 100%; }
</style>
<script>
 MathJax = {
   tex: {
     inlineMath: [['$', '$'], ['\\\\(', '\\\\)']],
     displayMath: [['$$', '$$'], ['\\\\[', '\\\\]']],
     tags: 'ams'
   },
   svg: { fontCache: 'global' }
 };
</script>
<script src="https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-svg.js"></script>
</head>
<body>
__CONTENT__
</body>
</html>
"""


def make_session():
    """带会话的 GET：403（反爬挑战）时用同一会话重试，Cookie 留存后即可通过。"""
    session = requests.Session()
    session.headers.update({"User-Agent": UA})

    def get(url):
        last_err = None
        for attempt in range(1, RETRIES + 1):
            try:
                resp = session.get(url, timeout=TIMEOUT)
                if resp.status_code == 403 and attempt < RETRIES:
                    time.sleep(DELAY * attempt)  # 挑战响应已种 Cookie，原样重试
                    continue
                resp.raise_for_status()
                return resp.text
            except Exception as e:  # noqa: BLE001
                last_err = e
                print(f"    [warn] 第 {attempt}/{RETRIES} 次请求失败: {url} -> {e}")
                time.sleep(DELAY * attempt)
        raise RuntimeError(f"请求彻底失败: {url} -> {last_err}")

    return get


def split_categories(cats):
    """['信息时代', '数学研究'] -> 原样；空 -> [_未分类]。"""
    parts = [str(c).strip() for c in (cats or []) if str(c).strip()]
    return parts or ["_未分类"]


def article_dirs(art):
    """按全部分类和日期算出所有落盘目录（每个分类一份完整副本）。"""
    raw_date = art.get("date", "")
    date_path = Path(raw_date[:4]) / raw_date[5:7] if re.fullmatch(
        r"\d{4}-\d{2}-\d{2}", raw_date) else Path(NO_DATE_DIR)
    return [ARTICLES_DIR / cat / date_path / art["slug"]
            for cat in split_categories(art.get("categories", []))]


def scan_disk():
    """扫描磁盘，返回 (已有正文的 slug 集合, slug->meta 路径列表)。slug 即文章 ID。"""
    slugs, metas = set(), {}
    for content in ARTICLES_DIR.rglob("content.html"):
        slugs.add(content.parent.name)
    for meta_path in ARTICLES_DIR.rglob("meta.json"):
        metas.setdefault(meta_path.parent.name, []).append(meta_path)
    return slugs, metas


def remove_stale_copies(slug, keep_dirs):
    """refresh 时删除该 slug 不在新目录集合里的旧副本。"""
    keep = {str(d.resolve()) for d in keep_dirs}
    stale = [p.parent for p in ARTICLES_DIR.rglob("content.html")
             if p.parent.name == slug and str(p.parent.resolve()) not in keep]
    for folder in stale:
        shutil.rmtree(folder)
    if stale:
        print(f"  [info] {slug}: 清理 {len(stale)} 个旧目录副本")


def parse_post_head(head, category):
    """解析列表页的一个 div.PostHead，返回元数据 dict（该分类视角）。"""
    a = head.select_one("h2 a") or head.select_one("h1 a") or head.select_one("h3 a")
    if not a or not a.get("href"):
        return None
    url = urljoin(BASE, a["href"])
    m = re.search(r"/archives/(\d+)", url)
    if not m:
        return None
    submitted = head.select_one("span.submitted")
    date = ""
    if submitted:
        dm = re.search(r"\d{4}-\d{2}-\d{2}", submitted.get_text(" ", strip=True))
        date = dm.group(0) if dm else ""
    return {
        "id": m.group(1),
        "url": url,
        "title": a.get_text(" ", strip=True),
        "date": date,
        "category": category,
    }


def crawl_listing(get):
    """逐分类翻页，返回全量文章列表（primary=第一个命中的分类，categories=全部命中分类）。"""
    by_id = {}
    for cat_cn, cat_slug in CATEGORIES:
        cat_total, page = 0, 1
        while page <= MAX_PAGES_PER_CATEGORY:
            url = f"{BASE}/category/{cat_slug}/" if page == 1 else f"{BASE}/category/{cat_slug}/{page}/"
            html = get(url)
            soup = BeautifulSoup(html, "html.parser")
            heads = soup.select("div.PostHead")
            entries = [p for p in (parse_post_head(h, cat_cn) for h in heads) if p]
            if not entries:
                break
            for p in entries:
                if p["id"] not in by_id:
                    by_id[p["id"]] = {
                        "slug": p["id"],
                        "url": p["url"],
                        "title": p["title"],
                        "date": p["date"],
                        "primary_category": cat_cn,
                        "categories": [cat_cn],
                    }
                elif cat_cn not in by_id[p["id"]]["categories"]:
                    by_id[p["id"]]["categories"].append(cat_cn)
            cat_total += len(entries)
            page += 1
            time.sleep(DELAY)
        print(f"  {cat_cn}({cat_slug}): {cat_total} 条")
    return list(by_id.values())


def extract_article_content(html, page_url):
    """提取正文（div.PostContent），相对路径图片/链接转绝对地址。"""
    soup = BeautifulSoup(html, "html.parser")
    node = soup.select_one("div.PostContent") or soup.select_one("div.Post")
    if not node:
        return ""
    for tag in node.select("img[src], a[href]"):
        attr = "src" if tag.has_attr("src") else "href"
        if not tag[attr].lower().startswith(("http://", "https://", "data:", "#")):
            tag[attr] = urljoin(page_url, tag[attr])
    return str(node)


def fetch_article(art, get, refresh=False):
    """抓单篇（仅一次网络请求），解析后写入所有分类副本目录。"""
    html = get(art["url"])
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.select_one("h1")
    if h1:
        art["title"] = h1.get_text(" ", strip=True)  # 详情页标题更完整
    content = extract_article_content(html, art["url"])
    page = (STANDALONE_TEMPLATE
            .replace("__TITLE__", art["title"])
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
        print(f"    [warn] 未找到正文容器: {art['url']}（已存空 content.html）")
        return False
    return True


def main():
    # 用法: crawl_sujianlin_blog.py [limit] [refresh]
    args = sys.argv[1:]
    limit = int(args[0]) if args and args[0].isdigit() else None
    refresh = "refresh" in args
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)

    get = make_session()
    print("== 第 1 步: 逐分类翻页抓列表 ==")
    articles = crawl_listing(get)

    old_index = []
    if INDEX_PATH.exists():
        old_index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    old_slugs = {a["slug"] for a in old_index}
    current_slugs = {a["slug"] for a in articles}
    new_slugs = current_slugs - old_slugs
    print(f"列表抓取完成: 共 {len(articles)} 篇, 相比上次新增 {len(new_slugs)} 篇")

    slugs_on_disk, _ = scan_disk()
    todo = [a for a in articles
            if refresh or a["slug"] not in slugs_on_disk]
    if limit is not None:
        todo = todo[:limit]
    print(f"== 第 2 步: 抓取正文, 待抓 {len(todo)} 篇 ==")
    ok, empty, failed = 0, 0, []
    for i, art in enumerate(todo, 1):
        try:
            if fetch_article(art, get, refresh):
                ok += 1
            else:
                empty += 1
        except Exception as e:  # noqa: BLE001
            failed.append(art["slug"])
            print(f"    [error] {art['slug']}: {e}")
        if i % 50 == 0 or i == len(todo):
            print(f"  进度 {i}/{len(todo)} (成功 {ok}, 空正文 {empty}, 失败 {len(failed)})")

    # index.json 最后写（main 循环里 title 可能被详情页更新）
    INDEX_PATH.write_text(
        json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")

    print("== 完成 ==")
    n_copies = sum(1 for _ in ARTICLES_DIR.rglob("content.html"))
    print(f"总文章数: {len(articles)} | 磁盘正文副本数: {n_copies} | 本次新增列表条目: {len(new_slugs)}")
    print(f"本次抓正文: 成功 {ok} + 空正文 {empty} + 失败 {len(failed)}")
    if failed:
        print("失败清单: " + ", ".join(failed))


if __name__ == "__main__":
    main()
