import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import zlib
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, "data")
CACHE_FILE = os.path.join(DATA_DIR, "article_cache.json")
SUMMARY_FILE = os.path.join(DATA_DIR, "summaries.json")
FETCH_LOG_FILE = os.path.join(DATA_DIR, "fetch_log.json")
LEGACY_CACHE_FILE = os.path.join(DATA_DIR, "memory.json")
HTML_FILE = os.path.join(SCRIPT_DIR, "index.html")
AUTH_CONFIG_FILE = "auth.json"
AUTH_TTL_DAYS = 7
AUTH_PBKDF2_ITERATIONS = 310000
DISCLAIMER_ZH = "本內容僅供個人非營利閱讀、技術研究與教學參考使用，版權歸原著作權人所有。使用者應遵守相關著作權法規，未經授權不得轉載、散布、修改或商用。"
DISCLAIMER_EN = (
    "This content is for personal non-profit reading, technical research and educational reference only. "
    "All copyrights belong to the original copyright holders. Users shall comply with relevant copyright laws "
    "and regulations. Reproduction, distribution, modification or commercial use without authorization is prohibited."
)
DISCLAIMER_PT = (
    "Este conteúdo destina-se apenas à leitura pessoal sem fins lucrativos, investigação técnica e referência "
    "educacional. Todos os direitos de autor pertencem aos respetivos titulares. O utilizador deve cumprir as leis "
    "e regulamentos de direitos de autor aplicáveis. É proibida a reprodução, distribuição, alteração ou utilização "
    "comercial sem autorização."
)
SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
})


def log(message):
    print(message, flush=True)


def load_auth_config():
    """讀取 auth.json（只含 salt 與加鹽雜湊，不含明文密碼）。

    auth.json 由本機專用工具 make_auth.py 產生，本程式只讀取、不產生任何雜湊。
    """
    path = os.path.join(SCRIPT_DIR, AUTH_CONFIG_FILE)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception as error:
        log("讀取 {} 失敗: {}".format(AUTH_CONFIG_FILE, error))
        return None
    salt_b64 = (data.get("salt_b64") or "").strip()
    hash_b64 = (data.get("hash_b64") or "").strip()
    if not salt_b64 or not hash_b64:
        return None
    try:
        iterations = int(data.get("iterations") or AUTH_PBKDF2_ITERATIONS)
    except Exception:
        iterations = AUTH_PBKDF2_ITERATIONS
    return {"salt_b64": salt_b64, "hash_b64": hash_b64, "iterations": iterations}


def get_auth_credentials():
    """回傳 (salt_b64, hash_b64, iterations)；auth.json 不存在時回傳 None。"""
    config = load_auth_config()
    if not config:
        return None
    return config["salt_b64"], config["hash_b64"], config["iterations"]


def parse_args():
    parser = argparse.ArgumentParser(description="抓取澳門日報指定日期版面")
    parser.add_argument("--date", help="日期，格式 YYYY-MM-DD；未指定時使用澳門時區今天")
    return parser.parse_args()


def get_target_date(value):
    if value:
        return datetime.strptime(value, "%Y-%m-%d").date()
    try:
        return datetime.now(ZoneInfo("Asia/Macau")).date()
    except Exception:
        return datetime.now().date()


def load_cache():
    cache_path = CACHE_FILE
    if not os.path.exists(cache_path) and os.path.exists(LEGACY_CACHE_FILE):
        os.replace(LEGACY_CACHE_FILE, CACHE_FILE)
    if not os.path.exists(cache_path):
        return {"articles": {}, "updated_at": None}
    try:
        with open(cache_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            return {"articles": {}, "updated_at": None}
        data.setdefault("articles", {})
        return data
    except Exception as error:
        log("讀取長期記憶失敗，將重新建立快取: {}".format(error))
        return {"articles": {}, "updated_at": None}


def save_cache(cache):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(CACHE_FILE, "w", encoding="utf-8") as handle:
        json.dump(cache, handle, ensure_ascii=False, indent=2)


def macau_now():
    try:
        return datetime.now(ZoneInfo("Asia/Macau"))
    except Exception:
        return datetime.now()


def record_fetch_log(target_date, article_count):
    """記錄每日版面第一次成功抓到的澳門時間，用來觀察澳門日報實際更新時間，方便日後微調排程。"""
    key = target_date.isoformat()
    data = {}
    if os.path.exists(FETCH_LOG_FILE):
        try:
            with open(FETCH_LOG_FILE, "r", encoding="utf-8") as handle:
                data = json.load(handle) or {}
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}
    entry = data.get(key) or {}
    now_text = macau_now().strftime("%Y-%m-%d %H:%M:%S")
    entry.setdefault("first_seen_at", now_text)
    entry["last_run_at"] = now_text
    entry["articles"] = article_count
    entry["attempts"] = int(entry.get("attempts", 0)) + 1
    data[key] = entry
    data = {k: data[k] for k in sorted(data)[-30:]}
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(FETCH_LOG_FILE, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    log("版面可見時間 {}（今日第 {} 次嘗試，{} 篇）".format(entry["first_seen_at"], entry["attempts"], article_count))


def load_summaries():
    """讀取 data/summaries.json（由 summarize_mdaily.py 產生），回傳 {文章網址: 摘要資料}。"""
    if not os.path.exists(SUMMARY_FILE):
        return {}
    try:
        with open(SUMMARY_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception as error:
        log("讀取 {} 失敗，本次不顯示摘要: {}".format(SUMMARY_FILE, error))
        return {}
    articles = data.get("articles")
    if not isinstance(articles, dict):
        return {}
    return {url: item for url, item in articles.items() if isinstance(item, dict) and item.get("summary")}


def cleanup_old_data(cache, today=None):
    if today is None:
        today = get_target_date(None)
    cutoff = today - timedelta(days=6)
    date_pattern = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
    removed_folders = 0

    if os.path.isdir(DATA_DIR):
        for name in os.listdir(DATA_DIR):
            folder_path = os.path.join(DATA_DIR, name)
            match = date_pattern.fullmatch(name)
            if not match or not os.path.isdir(folder_path):
                continue
            try:
                folder_date = datetime.strptime(name, "%Y%m%d").date()
            except ValueError:
                continue
            if folder_date < cutoff:
                shutil.rmtree(folder_path)
                removed_folders += 1

    articles = cache.get("articles", {})
    expired_urls = []
    for url in articles:
        match = re.search(r"/content/(\d{4})(\d{2})/(\d{2})/c\d+\.html(?:$|[?#])", url)
        if not match:
            continue
        try:
            article_date = datetime.strptime("".join(match.groups()), "%Y%m%d").date()
        except ValueError:
            continue
        if article_date < cutoff:
            expired_urls.append(url)
    for url in expired_urls:
        del articles[url]

    if removed_folders or expired_urls:
        log("清理 7 天前資料：{} 個日期資料夾、{} 篇文章快取".format(
            removed_folders, len(expired_urls)
        ))


def fetch_html(url):
    response = SESSION.get(url, timeout=30)
    response.raise_for_status()
    response.encoding = "utf-8"
    return response.text


def download_image(url, folder):
    if not url:
        return None
    full_url = urljoin("https://www.macaodaily.com", url)
    path_part = full_url.split("?", 1)[0].lower()
    extension = os.path.splitext(path_part)[1]
    if extension not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
        extension = ".jpg"
    filename = hashlib.sha1(full_url.encode("utf-8")).hexdigest() + extension
    local_path = os.path.join(folder, filename)
    relative_path = "data/{}/img/{}".format(os.path.basename(os.path.dirname(folder)), filename)
    if os.path.exists(local_path):
        return relative_path
    try:
        response = SESSION.get(full_url, timeout=30)
        response.raise_for_status()
        with open(local_path, "wb") as handle:
            handle.write(response.content)
        return relative_path
    except Exception as error:
        log("圖片下載失敗: {} ({})".format(full_url, error))
        return None


def extract_article(url, image_folder, cache):
    cached = cache["articles"].get(url)
    if cached:
        unique_elements = []
        seen_image_urls = set()
        for element in cached.get("elements", []):
            if element.get("type") == "image":
                source = element.get("src")
                if source.startswith("http://") or source.startswith("https://"):
                    source = download_image(source, image_folder)
                elif source.startswith("data/"):
                    local_path = os.path.join(SCRIPT_DIR, source.replace("/", os.sep))
                    if not os.path.exists(local_path):
                        source = None
                if not source:
                    continue
                if source in seen_image_urls:
                    continue
                seen_image_urls.add(source)
                element = dict(element)
                element["src"] = source
            unique_elements.append(element)
        cached["elements"] = unique_elements
        return cached

    html = fetch_html(url)
    soup = BeautifulSoup(html, "html.parser")
    title_tag = soup.select_one(".macao-article-title")
    title = title_tag.get_text(" ", strip=True) if title_tag else soup.title.get_text(strip=True)

    founder = soup.select_one("#ozoom founder-content")
    if not founder:
        founder = soup.select_one("founder-content")
    if not founder:
        return {"title": title, "elements": [], "failed": True}

    elements = []
    seen_image_urls = set()
    for node in founder.find_all(["p", "img"], recursive=True):
        if node.name == "img":
            local_url = download_image(node.get("src"), image_folder)
            if local_url and local_url not in seen_image_urls:
                seen_image_urls.add(local_url)
                elements.append({"type": "image", "src": local_url, "caption": ""})
        elif node.name == "p":
            if node.find("img"):
                for img in node.find_all("img"):
                    local_url = download_image(img.get("src"), image_folder)
                    if local_url and local_url not in seen_image_urls:
                        seen_image_urls.add(local_url)
                        elements.append({"type": "image", "src": local_url, "caption": ""})
                continue
            text = node.get_text(" ", strip=True)
            if text:
                elements.append({"type": "text", "text": text})

    article = {"title": title, "elements": elements, "failed": False}
    cache["articles"][url] = article
    return article


def scrape_day(target_date, cache):
    compact = target_date.strftime("%Y%m%d")
    folder_name = target_date.strftime("%Y%m%d")
    cleanup_old_data(cache)
    date_folder = os.path.join(DATA_DIR, folder_name)
    image_folder = os.path.join(date_folder, "img")
    os.makedirs(image_folder, exist_ok=True)

    day_url = "https://www.macaodaily.com/column/{}/{}/colA01.html".format(
        target_date.strftime("%Y%m"), target_date.strftime("%d")
    )
    html = fetch_html(day_url)
    soup = BeautifulSoup(html, "html.parser")
    paper_previews = {}
    for image in soup.select("img.paper-img-layout"):
        image_url = image.get("data-src") or image.get("src")
        if not image_url:
            continue
        image_name = os.path.basename(urlparse(image_url).path)
        layout_id = image_name.split("_", 1)[0]
        if layout_id.isdigit():
            paper_previews[layout_id] = image_url

    editions = []

    for item in soup.select(".macao-toc-all .macao-toc-item"):
        heading = item.find(["h3", "h2"])
        edition_title = heading.get_text(" ", strip=True) if heading else "未知版面"
        preview_url = paper_previews.get(item.get("data-layout-id"))
        articles = []
        seen = set()
        for link in item.select("li a"):
            href = link.get("href")
            if not href:
                continue
            article_url = urljoin(day_url, href)
            if article_url in seen:
                continue
            seen.add(article_url)
            article = extract_article(article_url, image_folder, cache)
            articles.append({
                "title": article.get("title") or link.get_text(" ", strip=True),
                "url": article_url,
                "elements": article.get("elements", []),
            })
        if articles:
            editions.append({
                "title": edition_title,
                "preview_url": preview_url,
                "articles": articles,
            })

    if not editions:
        raise RuntimeError("未找到 .macao-toc-all .macao-toc-item 資料，可能當日未出報或網站版面已變更")
    cache["updated_at"] = datetime.now().isoformat(timespec="seconds")
    save_cache(cache)
    return compact, editions


def esc(value):
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def generate_html(target_date, editions):
    date_text = target_date.strftime("%Y-%m-%d")
    credentials = get_auth_credentials()
    if credentials:
        auth_salt_b64, auth_hash_b64, auth_iterations = credentials
    else:
        log("未找到 {}，本次輸出不含密碼閘門（如需密碼閘門，在本機執行 make_auth.py）.".format(
            AUTH_CONFIG_FILE))
        auth_salt_b64 = ""
        auth_hash_b64 = ""
        auth_iterations = AUTH_PBKDF2_ITERATIONS
    cards = []
    desktop = []
    article_index = 0
    mobile_editions = []

    for edition_index, edition in enumerate(editions, start=1):
        edition_quick_items = {
            "title": edition["title"],
            "articles": [],
        }
        mobile_editions.append(edition_quick_items)
        cards.append(
            '<details class="edition" id="edition-{}"{}><summary><h3>{}</h3><span>{} 篇</span>{}</summary><div class="cards">'.format(
                edition_index,
                " open" if edition_index == 1 else "",
                esc(edition["title"]),
                len(edition["articles"]),
                '<button type="button" class="edition-preview" data-title="{}" data-preview-url="{}">預覽</button>'.format(
                    esc(edition["title"]), esc(edition["preview_url"])
                ) if edition.get("preview_url") else "",
            )
        )
        desktop.append(
            '<details class="edition-block"{}><summary><h3>{}</h3><span>{} 篇</span>{}</summary><div class="article-links">'.format(
                " open" if edition_index == 1 else "",
                esc(edition["title"]),
                len(edition["articles"]),
                '<button type="button" class="edition-preview" data-title="{}" data-preview-url="{}">預覽</button>'.format(
                    esc(edition["title"]), esc(edition["preview_url"])
                ) if edition.get("preview_url") else "",
            )
        )
        for article in edition["articles"]:
            article_index += 1
            article_id = "article-{}".format(article_index)
            edition_quick_items["articles"].append({
                "id": article_id,
                "title": article["title"],
            })
            first_image = next((element["src"] for element in article["elements"] if element["type"] == "image"), "")
            preview = next((element["text"] for element in article["elements"] if element["type"] == "text"), "")

            image_html = '<img src="{}" alt="" loading="lazy">'.format(esc(first_image)) if first_image else '<div class="no-image">澳門日報</div>'
            cards.append(
                '<article class="card" data-target="{}"><{}{}{}<div class="card-copy"><h3>{}</h3><p>{}</p></div></article>'.format(
                    article_id,
                    "a",
                    ' href="{}"'.format(esc(article["url"])) if False else "",
                    "",
                    esc(article["title"]),
                    esc(preview[:90]),
                ).replace("<a", "<div").replace("</a>", "</div>")
            )
            # Replace with a card containing the image wrapper for browser-safe HTML.
            cards[-1] = '<article class="card" data-edition="{}" data-target="{}"><div class="card-image">{}</div><div class="card-copy"><h3>{}</h3><p>{}</p></div></article>'.format(
                edition_index - 1, article_id, image_html, esc(article["title"]), esc(preview[:90])
            )

            desktop.append('<button type="button" class="article-link" data-target="{}">{}</button>'.format(
                article_id, esc(article["title"])
            ))
        cards.append("</div></details>")
        desktop.append("</div></details>")

    article_panels = []
    article_index = 0
    is_first_article = True
    summaries = load_summaries()
    has_summary = False
    for edition in editions:
        for article in edition["articles"]:
            article_index += 1
            article_id = "article-{}".format(article_index)
            body = []
            for element in article["elements"]:
                if element["type"] == "text":
                    body.append("<p>{}</p>".format(esc(element["text"])))
                else:
                    body.append('<figure><img src="{}" alt="" loading="lazy"></figure>'.format(esc(element["src"])))
            summary = summaries.get(article["url"]) or {}
            summary_block = ""
            if summary.get("summary"):
                has_summary = True
                points = [p for p in summary.get("points", []) if p][:4]
                tags = [t for t in summary.get("tags", []) if t][:6]
                summary_block = '<div class="article-summary" hidden><h4>AI 摘要</h4><p>{}</p>{}{}</div>'.format(
                    esc(summary["summary"]),
                    "<ul>{}</ul>".format("".join("<li>{}</li>".format(esc(p)) for p in points)) if points else "",
                    '<div class="summary-tags">{}</div>'.format("".join("<span>{}</span>".format(esc(t)) for t in tags)) if tags else "",
                )
            article_panels.append(
                '<article class="article-panel{}" id="{}"><h1>{}</h1>{}<div class="article-body">{}</div><footer class="article-footer"><a class="source" href="{}" target="_blank" rel="noopener">閱讀原始版面</a><div class="disclaimer"><p>{}</p><p lang="en">{}</p><p lang="pt">{}</p></div></footer></article>'.format(
                    " active" if is_first_article else "",
                    article_id,
                    esc(article["title"]),
                    summary_block,
                    "".join(body),
                    esc(article["url"]),
                    esc(DISCLAIMER_ZH),
                    esc(DISCLAIMER_EN),
                    esc(DISCLAIMER_PT),
                )
            )
            is_first_article = False

    html = """<!doctype html>
<html lang="zh-Hant-MO">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#174a73">
<title>澳門日報 {date}</title>
<link rel="icon" type="image/png" sizes="192x192" href="icon-192.png">
<link rel="icon" type="image/png" sizes="512x512" href="icon-512.png">
<link rel="apple-touch-icon" sizes="180x180" href="apple-touch-icon-180.png">
<link rel="manifest" href="manifest.json">
<meta name="application-name" content="澳門日報">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="澳門日報">
<meta name="format-detection" content="telephone=no">
<script>
(function(){{
 try{{if(Number(localStorage.getItem('mdaily2026_gate_until')||0)>Date.now())document.documentElement.classList.add('gate-ok')}}catch(error){{}}
 try{{if(!'{auth_hash_b64}')document.documentElement.classList.add('gate-ok')}}catch(error){{}}
}})();
</script>
<style>
:root{{--ink:#18314a;--blue:#174a73;--paper:#f4f6f8;--line:#dde4ea}}
*{{box-sizing:border-box}}body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Microsoft JhengHei","Segoe UI",sans-serif;color:#253746;background:var(--paper)}}
html:not(.gate-ok),html:not(.gate-ok) body{{overflow:hidden}}
html.gate-ok #gateOverlay{{display:none}}
#gateOverlay{{position:fixed;inset:0;z-index:10000;display:flex;align-items:center;justify-content:center;padding:20px;background:#f4f6f8}}
.gate-card{{width:100%;max-width:380px;padding:30px 24px;border-radius:16px;background:white;box-shadow:0 8px 30px rgba(0,0,0,.12);text-align:center}}
.gate-card h2{{margin:0 0 8px;font-size:23px;color:#18314a}}.gate-card p{{margin:0 0 20px;color:#71808c;font-size:14px}}
.gate-card input{{width:100%;padding:13px 14px;border:1px solid #ccd5dc;border-radius:9px;font-size:17px}}
.gate-card button{{width:100%;margin-top:12px;padding:13px;border:0;border-radius:9px;background:#174a73;color:white;font-size:16px;font-weight:700}}
.gate-error{{min-height:20px;margin-top:8px;color:#b42318;font-size:13px}}
.topbar{{height:64px;display:flex;align-items:center;justify-content:space-between;padding:0 20px;background:var(--blue);color:white;position:sticky;top:0;z-index:20}}
.topbar h1{{font-size:20px;margin:0}}.topbar time{{font-size:13px;opacity:.85}}
.desktop{{display:grid;grid-template-columns:340px minmax(0,1fr);height:calc(100vh - 64px)}}.sidebar{{overflow:auto;background:white;border-right:1px solid var(--line);padding:16px}}.reader{{overflow:auto;background:white;padding:8px}}
.edition-block{{margin-bottom:10px;border:1px solid var(--line);border-radius:8px;overflow:hidden}}.edition-block summary{{list-style:none;display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 12px;background:#edf4f8;cursor:pointer;user-select:none}}.edition-block summary::-webkit-details-marker{{display:none}}.edition-block summary::before{{content:"▸";color:var(--blue);font-size:13px;transition:transform .15s}}.edition-block[open] summary::before{{transform:rotate(90deg)}}.edition-block summary h3{{flex:1;font-size:16px;margin:0;color:var(--blue)}}.edition-block summary span{{font-size:12px;color:#71808c}}.article-links{{display:grid;gap:3px;padding:4px 6px 8px}}.article-link{{border:0;border-bottom:1px solid #edf1f4;background:white;text-align:left;padding:10px 8px;color:#314555;cursor:pointer;line-height:1.4}}.article-link:hover,.article-link.active{{background:#eaf2f7;color:#174a73}}
.article-panel{{display:none;max-width:100%;margin:auto}}.article-panel.active{{display:block}}.article-panel h1{{font-size:32px;line-height:1.35;margin:8px 0 24px}}.article-body{{font-size:18px;line-height:1.9}}.article-body p{{margin:0 0 18px;text-indent:2em;text-align:justify}}figure{{margin:20px 0}}figure img{{display:block;width:100%;max-height:70vh;object-fit:contain;background:#f1f3f5}}.article-footer{{margin:28px 0 50px;padding-top:16px;border-top:1px solid #e6eaee}}.source{{display:inline-block;margin:0 0 16px;color:var(--blue)}}.disclaimer{{color:#87939e;font-size:13px;line-height:1.75;overflow-wrap:anywhere}}.disclaimer p{{margin:0 0 14px}}.disclaimer p:last-child{{margin-bottom:0}}
.mobile{{display:none}}.mobile-header{{padding:18px 16px 10px}}.mobile-header h1{{font-size:22px;margin:0 0 4px}}.mobile-header time{{color:#71808c;font-size:13px}}.edition{{margin:8px 10px 22px;border:1px solid var(--line);border-radius:10px;background:white;overflow:hidden}}.edition summary{{list-style:none;display:flex;align-items:center;justify-content:space-between;gap:8px;padding:12px 14px;background:#edf4f8;cursor:pointer}}.edition summary::-webkit-details-marker{{display:none}}.edition summary::before{{content:"▸";color:var(--blue);font-size:13px}}.edition[open] summary::before{{transform:rotate(90deg);display:inline-block}}.edition summary h3{{flex:1;font-size:15px;margin:0;color:var(--blue)}}.edition summary span{{font-size:12px;color:#71808c}}.edition .cards{{padding:10px}}.cards{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}}.card{{background:white;border:1px solid #edf1f4;border-radius:10px;overflow:hidden;box-shadow:0 2px 10px rgba(27,49,67,.08);cursor:pointer}}.card-image{{height:150px;background:#edf1f4}}.card-image img{{width:100%;height:100%;object-fit:cover}}.no-image{{height:100%;display:grid;place-items:center;color:#9aa7af}}.card-copy{{padding:10px}}.card-copy h3{{font-size:15px;line-height:1.4;margin:0 0 5px}}.card-copy p{{font-size:12px;line-height:1.5;color:#71808c;margin:0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}}
.edition-preview{{flex:none;border:1px solid #c9d8e3;border-radius:14px;padding:4px 10px;background:white;color:var(--blue);font-size:12px;font-weight:700;cursor:pointer}}
.edition-preview:hover{{background:var(--blue);color:white}}
.preview-dialog{{width:min(96vw,1400px);max-width:96vw;height:94vh;max-height:94vh;padding:8px;border:0;border-radius:12px;background:white;box-shadow:0 12px 48px rgba(0,0,0,.28)}}
.preview-dialog::backdrop{{background:rgba(15,35,50,.65)}}
.preview-toolbar{{height:42px;display:flex;align-items:center;justify-content:space-between;gap:10px;padding:0 8px 8px;color:var(--ink)}}.preview-toolbar h2{{font-size:16px;margin:0;flex:1}}.preview-zoom-controls{{display:flex;align-items:center;gap:5px}}.preview-zoom-controls button,.preview-close{{border:0;border-radius:7px;min-width:34px;height:32px;background:#edf1f4;color:#334;font-size:16px;cursor:pointer}}.preview-close{{border-radius:50%;font-size:20px}}
.preview-image-wrap{{height:calc(100% - 42px);display:flex;align-items:center;justify-content:center;overflow:auto;background:#f4f6f8;overscroll-behavior:contain;touch-action:none}}.preview-image-wrap img{{display:block;max-width:100%;max-height:100%;width:auto;height:auto;object-fit:contain;transform:scale(1);transform-origin:center;touch-action:none;user-select:none;-webkit-user-drag:none;cursor:grab}}
.install{{position:fixed;right:16px;bottom:calc(16px + env(safe-area-inset-bottom,0px));border:0;border-radius:22px;padding:11px 16px;background:#174a73;color:white;font-size:15px;font-weight:700;box-shadow:0 4px 16px rgba(0,0,0,.18);display:none;z-index:30}}.install.show{{display:block}}
.install-help{{width:min(92vw,420px);border:0;border-radius:16px;padding:22px;background:white;box-shadow:0 12px 48px rgba(0,0,0,.28)}}
.install-help::backdrop{{background:rgba(15,35,50,.55)}}
.install-help h2{{font-size:19px;margin:0 0 6px;color:#18314a}}
.install-help-note{{margin:0 0 14px;color:#71808c;font-size:13px;line-height:1.6}}
.install-help ol{{margin:0 0 16px;padding-left:20px;color:#314555;font-size:14px;line-height:1.75}}
.install-help button{{width:100%;padding:12px;border:0;border-radius:9px;background:#174a73;color:white;font-size:15px;font-weight:700}}
.summary-fab{{position:fixed;z-index:40;left:16px;bottom:calc(16px + env(safe-area-inset-bottom,0px));border:0;border-radius:22px;padding:10px 15px;background:#b01b26;color:white;font-size:14px;font-weight:700;box-shadow:0 4px 14px rgba(0,0,0,.22);display:none}}
.summary-fab.show{{display:block}}
#summaryBtn{{left:356px}}
#summaryCard{{left:356px}}
.summary-card{{position:fixed;z-index:41;left:16px;bottom:calc(76px + env(safe-area-inset-bottom,0px));width:min(90vw,380px);max-height:55vh;overflow:auto;background:white;border-radius:14px;padding:16px 16px 14px;box-shadow:0 10px 32px rgba(0,0,0,.22);display:none}}
.summary-card.show{{display:block}}
.summary-card h4{{margin:0 0 8px;font-size:15px;color:#b01b26}}
.summary-card p{{margin:0 0 10px;font-size:14px;line-height:1.7;color:#2c3e50}}
.summary-card ul{{margin:0 0 10px;padding-left:20px;font-size:13px;line-height:1.7;color:#314555}}
.summary-tags{{display:flex;flex-wrap:wrap;gap:6px}}
.summary-tags span{{background:#f8e8e9;color:#b01b26;border-radius:10px;padding:2px 9px;font-size:12px}}
.summary-close{{position:absolute;top:8px;right:10px;border:0;background:none;font-size:18px;color:#71808c;cursor:pointer}}
@media(max-width:767px){{#summaryBtn{{display:none!important}}}}
.article-appbar{{position:sticky;top:0;z-index:5;display:flex;align-items:center;justify-content:space-between;padding:10px 12px;background:white;border-bottom:1px solid #ddd}}
.article-appbar button{{border:0;background:none;color:#174a73;padding:8px;border-radius:8px;font-size:15px}}
.floating-actions{{position:fixed;inset:0;z-index:45;pointer-events:none}}
.floating-actions button{{position:fixed;bottom:calc(16px + env(safe-area-inset-bottom,0px));height:48px;border:0;background:#174a73;color:white;box-shadow:0 4px 14px rgba(0,0,0,.22);font-size:18px;pointer-events:auto}}
.floating-actions .quick-articles{{left:50%;transform:translateX(-50%);border-radius:24px;padding:0 18px;font-size:14px;font-weight:700;white-space:nowrap}}
.floating-actions #goTopArticle{{right:16px;width:48px;border-radius:50%;opacity:0;visibility:hidden;transition:opacity .2s,visibility .2s}}
.floating-actions #goTopArticle.show{{opacity:1;visibility:visible}}
.floating-actions .summary-fab{{left:16px;height:44px;border-radius:24px;padding:0 16px;font-size:14px;font-weight:700;background:#b01b26;display:none}}
.floating-actions .summary-fab.show{{display:block}}
.sheet-backdrop{{touch-action:none;position:fixed;inset:0;z-index:50;display:flex;align-items:flex-end;background:rgba(15,35,50,.38);opacity:0;visibility:hidden;transition:opacity .3s ease,visibility 0s linear .3s}}
.sheet-backdrop.open{{opacity:1;visibility:visible;transition:opacity .3s ease,visibility 0s linear 0s}}
.bottom-sheet{{width:100%;max-height:70vh;background:white;border-radius:18px 18px 0 0;padding:0 12px env(safe-area-inset-bottom,12px);overflow:auto;box-shadow:0 -8px 24px rgba(0,0,0,.18);transform:translateY(100%);transition:transform .3s cubic-bezier(.32,.72,0,1);will-change:transform;overscroll-behavior:contain;-webkit-overflow-scrolling:touch}}
.sheet-backdrop.open .bottom-sheet{{transform:translateY(0)}}
.sheet-top{{position:sticky;top:0;z-index:3;background:white;padding-top:8px;border-radius:18px 18px 0 0;touch-action:none}}
.sheet-handle{{width:44px;height:4px;border-radius:4px;background:#ccd5dc;margin:0 auto 8px;position:relative;cursor:grab;touch-action:none}}
.sheet-handle::before{{content:"";position:absolute;left:-60px;right:-60px;top:-14px;bottom:-14px}}
.sheet-handle.grabbing{{cursor:grabbing;background:#aab7c2}}
.sheet-header{{display:flex;align-items:center;justify-content:space-between;padding:4px 4px 8px;touch-action:none}}.sheet-header h2{{font-size:18px;margin:0;color:#253746}}.sheet-header button{{border:0;background:none;font-size:20px;color:#71808c;padding:6px;touch-action:auto}}
.sheet-list{{display:grid;gap:6px;padding:8px 0 14px}}.sheet-item{{border:0;border-bottom:1px solid #edf1f4;background:white;text-align:left;padding:13px 10px;border-radius:8px;color:#314555;font-size:16px;line-height:1.4}}.sheet-item.active{{background:#eaf2f7;color:#174a73;font-weight:700}}
.sheet-next{{display:flex;flex-direction:column;gap:2px;align-items:flex-start;width:100%;margin:8px 0 2px;padding:13px 12px;border:1px dashed #c3d0da;border-radius:10px;background:#f6fafc;color:#174a73;text-align:left;cursor:pointer}}
.sheet-next-label{{font-size:15px;font-weight:700}}
.sheet-next-title{{font-size:12px;font-weight:400;color:#71808c}}
.sheet-next:active{{background:#eaf2f7}}
@media(max-width:767px){{.topbar{{height:52px}}.topbar h1{{font-size:17px}}.desktop{{display:none}}.mobile{{display:block;padding-bottom:20px}}.cards{{grid-template-columns:1fr}}.card{{display:grid;grid-template-columns:120px 1fr}}.card-image{{height:110px}}.source{{font-size:14px}}}}
@media(min-width:768px){{.mobile{{display:none}}}}
</style>
</head>
<body data-summary="{summary_flag}">
<div id="gateOverlay">
 <form class="gate-card" id="gateForm">
  <h2>澳門日報</h2>
  <p>請輸入密碼以繼續閱讀；每 7 天需重新驗證。</p>
  <input id="gateInput" type="password" autocomplete="current-password" placeholder="輸入密碼" required>
  <div class="gate-error" id="gateError" role="status"></div>
  <button type="submit">驗證並進入</button>
 </form>
</div>
<header class="topbar"><h1>澳門日報</h1><time>{date}</time></header>
<main class="desktop"><aside class="sidebar">{desktop_html}</aside><section class="reader" id="reader">{panels}</section></main>
<main class="mobile"><header class="mobile-header"><h1>澳門日報</h1><time>發報日期：{date}</time></header>{cards_html}</main>
<dialog class="preview-dialog" id="editionPreviewDialog"><div class="preview-toolbar"><h2 id="editionPreviewTitle"></h2><div class="preview-zoom-controls"><button type="button" id="zoomOutPreview" aria-label="縮小">−</button><button type="button" id="resetPreviewZoom">適合</button><button type="button" id="zoomInPreview" aria-label="放大">+</button></div><button class="preview-close" id="closeEditionPreview" aria-label="關閉預覽">×</button></div><div class="preview-image-wrap"><img id="editionPreviewImage" alt="報紙版面預覽"></div></dialog>
<button class="install" id="installBtn">安裝 App</button>
<dialog class="install-help" id="installHelpDialog">
 <h2>把「澳門日報」加到手機主畫面</h2>
 <p class="install-help-note">安裝後可全螢幕閱讀，並可離線開啟最近抓取的內容。</p>
 <ol>
  <li><b>iPhone／iPad</b>：用 Safari 開啟本頁 → 按下方「分享」圖示 → 選「加入主畫面」→ 按「加入」。</li>
  <li><b>Android</b>：用 Chrome 開啟 → 右上角「⋮」→ 選「安裝應用程式」或「加到主畫面」。</li>
  <li><b>電腦</b>：Chrome／Edge 網址列右側的安裝圖示，或本頁右下角「安裝 App」。</li>
 </ol>
 <button type="button" id="closeInstallHelp">知道了</button>
</dialog>
<button class="summary-fab" id="summaryBtn" type="button">AI 摘要</button>
<div class="summary-card" id="summaryCard"><button class="summary-close" id="closeSummaryCard" aria-label="關閉摘要">×</button><div id="summaryCardBody"></div></div>
<script>
const editionQuickData={edition_quick_data};
const editionPreviewDialog=document.getElementById('editionPreviewDialog');
const editionPreviewTitle=document.getElementById('editionPreviewTitle');
const editionPreviewImage=document.getElementById('editionPreviewImage');
const previewImageWrap=document.querySelector('.preview-image-wrap');
let previewZoom=1;
const previewPointers=new Map();
let previewPinchStartDistance=0;
let previewPinchStartZoom=1;
let previewDragStart=null;

function setPreviewZoom(value){{
 previewZoom=Math.max(1,Math.min(4,value));
 editionPreviewImage.style.transform='scale('+previewZoom+')';
 editionPreviewImage.style.cursor=previewZoom>1?'grab':'default';
}}

function previewPointerDistance(){{
 const points=Array.from(previewPointers.values());
 if(points.length<2)return 0;
 return Math.hypot(points[0].x-points[1].x,points[0].y-points[1].y);
}}

function resetPreviewDrag(){{
 const point=previewPointers.values().next().value;
 previewDragStart=point?{{x:point.x,y:point.y,left:previewImageWrap.scrollLeft,top:previewImageWrap.scrollTop}}:null;
}}

document.querySelectorAll('.edition-preview').forEach(button=>button.addEventListener('click',event=>{{
 event.preventDefault();
 event.stopPropagation();
 editionPreviewTitle.textContent=button.dataset.title+' 版面預覽';
 setPreviewZoom(1);
 previewImageWrap.scrollLeft=0;
 previewImageWrap.scrollTop=0;
 editionPreviewImage.src=button.dataset.previewUrl;
 editionPreviewDialog.showModal();
}}));
editionPreviewImage.addEventListener('load',()=>setPreviewZoom(1));
document.getElementById('zoomInPreview').addEventListener('click',()=>setPreviewZoom(previewZoom+0.25));
document.getElementById('zoomOutPreview').addEventListener('click',()=>setPreviewZoom(previewZoom-0.25));
document.getElementById('resetPreviewZoom').addEventListener('click',()=>{{
 setPreviewZoom(1);
 previewImageWrap.scrollLeft=0;
 previewImageWrap.scrollTop=0;
}});
editionPreviewImage.addEventListener('pointerdown',event=>{{
 event.preventDefault();
 editionPreviewImage.setPointerCapture(event.pointerId);
 previewPointers.set(event.pointerId,{{x:event.clientX,y:event.clientY}});
 if(previewPointers.size===2){{
  previewPinchStartDistance=previewPointerDistance();
  previewPinchStartZoom=previewZoom;
  previewDragStart=null;
 }}else{{
  resetPreviewDrag();
 }}
}});
editionPreviewImage.addEventListener('pointermove',event=>{{
 if(!previewPointers.has(event.pointerId))return;
 previewPointers.set(event.pointerId,{{x:event.clientX,y:event.clientY}});
 if(previewPointers.size>=2){{
  const distance=previewPointerDistance();
  if(previewPinchStartDistance>0)setPreviewZoom(previewPinchStartZoom*distance/previewPinchStartDistance);
 }}else if(previewZoom>1&&previewDragStart){{
  previewImageWrap.scrollLeft=previewDragStart.left-(event.clientX-previewDragStart.x);
  previewImageWrap.scrollTop=previewDragStart.top-(event.clientY-previewDragStart.y);
 }}
}});
function finishPreviewPointer(event){{
 previewPointers.delete(event.pointerId);
 previewPinchStartDistance=0;
 resetPreviewDrag();
}}
editionPreviewImage.addEventListener('pointerup',finishPreviewPointer);
editionPreviewImage.addEventListener('pointercancel',finishPreviewPointer);
document.getElementById('closeEditionPreview').addEventListener('click',()=>editionPreviewDialog.close());
editionPreviewDialog.addEventListener('click',event=>{{if(event.target===editionPreviewDialog)editionPreviewDialog.close()}});
const gateSalt="{auth_salt_b64}";
const gateHash="{auth_hash_b64}";
const gateIterations={auth_iterations};
document.getElementById('gateForm').addEventListener('submit',async event=>{{
 event.preventDefault();
 const errorBox=document.getElementById('gateError');
 const button=event.currentTarget.querySelector('button');
 button.disabled=true;
 errorBox.textContent='';
 try{{
  if(!window.crypto||!window.crypto.subtle)throw new Error('請透過 localhost 或 HTTPS 開啟此驗證頁面。');
  const salt=Uint8Array.from(atob(gateSalt),character=>character.charCodeAt(0));
  const expected=gateHash;
  const key=await crypto.subtle.importKey('raw',new TextEncoder().encode(document.getElementById('gateInput').value),'PBKDF2',false,['deriveBits']);
  const bits=await crypto.subtle.deriveBits({{name:'PBKDF2',salt:salt,iterations:gateIterations,hash:'SHA-256'}},key,256);
  const actual=btoa(String.fromCharCode(...new Uint8Array(bits)));
  if(actual!==expected){{errorBox.textContent='密碼不正確，請重試。';return}}
  localStorage.setItem('mdaily2026_gate_until',String(Date.now()+{auth_ttl_ms}));
  document.documentElement.classList.add('gate-ok');
 }}catch(error){{errorBox.textContent=error.message||'驗證失敗，請重試。'}}
 finally{{button.disabled=false}}
}});
let deferredPrompt;
const install=document.getElementById('installBtn');
const installHelp=document.getElementById('installHelpDialog');
const isStandalone=matchMedia('(display-mode: standalone)').matches||navigator.standalone===true;
const isIOS=/iPad|iPhone|iPod/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1);
function openInstallHelp(){{if(installHelp)installHelp.showModal()}}
if(!isStandalone&&isIOS)install.classList.add('show');
window.addEventListener('beforeinstallprompt',event=>{{event.preventDefault();deferredPrompt=event;if(!isStandalone)install.classList.add('show')}});
window.addEventListener('appinstalled',()=>{{deferredPrompt=null;install.classList.remove('show')}});
install.addEventListener('click',async()=>{{
 if(!deferredPrompt){{openInstallHelp();return}}
 const prompt=deferredPrompt;deferredPrompt=null;
 prompt.prompt();
 const choice=await prompt.userChoice;
 if(choice&&choice.outcome==='accepted')install.classList.remove('show');
}});
if(installHelp){{
 const closeInstallHelp=document.getElementById('closeInstallHelp');
 if(closeInstallHelp)closeInstallHelp.addEventListener('click',()=>installHelp.close());
 installHelp.addEventListener('click',event=>{{if(event.target===installHelp)installHelp.close()}});
}}
const hasSummary=document.body.getAttribute('data-summary')==='1';
function summaryHtmlFor(id){{
 const panel=document.getElementById(id);
 const block=panel?panel.querySelector('.article-summary'):null;
 return block?block.innerHTML:'';
}}
const summaryBtn=document.getElementById('summaryBtn');
const summaryCard=document.getElementById('summaryCard');
const summaryCardBody=document.getElementById('summaryCardBody');
function refreshSummary(){{
 if(!hasSummary||!summaryBtn)return;
 const active=document.querySelector('.article-panel.active');
 const html=active?summaryHtmlFor(active.id):'';
 summaryBtn.classList.toggle('show',Boolean(html));
 if(!html)summaryCard.classList.remove('show');
}}
if(summaryBtn)summaryBtn.addEventListener('click',()=>{{
 const active=document.querySelector('.article-panel.active');
 const html=active?summaryHtmlFor(active.id):'';
 if(!html)return;
 summaryCardBody.innerHTML=html;
 summaryCard.classList.toggle('show');
}});
const closeSummaryCard=document.getElementById('closeSummaryCard');
if(closeSummaryCard)closeSummaryCard.addEventListener('click',()=>summaryCard.classList.remove('show'));
refreshSummary();
document.querySelectorAll('.article-link').forEach(button=>button.addEventListener('click',()=>{{
document.querySelectorAll('.article-link').forEach(b=>b.classList.remove('active'));
document.querySelectorAll('.article-panel').forEach(p=>p.classList.remove('active'));
button.classList.add('active');
const panel=document.getElementById(button.dataset.target);panel.classList.add('active');panel.scrollIntoView({{block:'start'}});
refreshSummary();
}}));
document.querySelectorAll('.card').forEach(card=>card.addEventListener('click',()=>{{
const panel=document.getElementById(card.dataset.target);
if(!panel)return;
const editionIndex=Number(card.dataset.edition);
const dialog=document.createElement('dialog');
dialog.style.cssText='width:100vw;max-width:none;height:100vh;max-height:none;margin:0;border:0;padding:0;background:white;overflow:hidden;touch-action:pan-y';
dialog.innerHTML='<div class="article-appbar"><button id="closeArticle">← 返回</button></div><article id="mobileArticle" style="height:calc(100vh - 57px);overflow-y:auto;overscroll-behavior:contain;padding:20px 16px 100px"></article><div class="sheet-backdrop" id="editionSheetBackdrop"><aside class="bottom-sheet"><div class="sheet-top"><div class="sheet-handle"></div><div class="sheet-header"><h2 id="sheetEditionTitle"></h2><button id="closeEditionSheet" aria-label="關閉">×</button></div></div><div class="sheet-list" id="sheetArticleList"></div></aside></div><div class="floating-actions"><button class="summary-fab" id="summaryBtnMobile">AI 摘要</button><button class="quick-articles" id="openEditionSheet">本版其他新聞</button><button id="goTopArticle" aria-label="回到頂部">↑</button></div><div class="summary-card" id="summaryCardMobile"><button class="summary-close" id="closeSummaryCardMobile" aria-label="關閉摘要">×</button><div id="summaryCardBodyM"></div></div>';
document.body.appendChild(dialog);dialog.showModal();
const mobileArticle=dialog.querySelector('#mobileArticle');
const backdrop=dialog.querySelector('#editionSheetBackdrop');
const sheetTitle=dialog.querySelector('#sheetEditionTitle');
const sheetList=dialog.querySelector('#sheetArticleList');

function showMobileArticle(targetId){{
 const targetPanel=document.getElementById(targetId);
 if(!targetPanel)return;
 mobileArticle.innerHTML='<h1 style="font-size:26px">'+targetPanel.querySelector('h1').textContent+'</h1><div style="font-size:18px;line-height:1.9">'+targetPanel.querySelector('.article-body').innerHTML+'</div>'+targetPanel.querySelector('.article-footer').outerHTML;
 mobileArticle.scrollTop=0;
 updateGoTop();
 refreshSummaryMobile();
 mobileArticle.querySelectorAll('img').forEach(img=>{{
  img.addEventListener('error',()=>{{const figure=img.closest('figure');if(figure)figure.remove()}});
 }});
}}

const sheetPanel=backdrop.querySelector('.bottom-sheet');
const sheetHandle=backdrop.querySelector('.sheet-handle');
const sheetTop=backdrop.querySelector('.sheet-top');
let sheetDragging=false,sheetStartY=0,sheetDelta=0,sheetStartT=0;
let currentEdition=editionIndex;

function renderSheet(index){{
 const edition=editionQuickData[index];
 if(!edition)return;
 currentEdition=index;
 sheetTitle.textContent=edition.title;
 sheetList.innerHTML='';
 edition.articles.forEach(article=>{{
  const button=document.createElement('button');
  button.type='button';
  button.className='sheet-item'+(article.id===card.dataset.target?' active':'');
  button.textContent=article.title;
  button.addEventListener('click',()=>{{
   card.dataset.target=article.id;
   sheetList.querySelectorAll('.sheet-item').forEach(item=>item.classList.remove('active'));
   button.classList.add('active');
   showMobileArticle(article.id);
   closeEditionSheet();
  }});
  sheetList.appendChild(button);
 }});
 const nextEdition=editionQuickData[index+1];
 if(nextEdition){{
  const nextButton=document.createElement('button');
  nextButton.type='button';
  nextButton.className='sheet-next';
  const label=document.createElement('span');
  label.className='sheet-next-label';
  label.textContent='下一版 →';
  const sub=document.createElement('span');
  sub.className='sheet-next-title';
  sub.textContent=nextEdition.title+'（'+nextEdition.articles.length+' 篇）';
  nextButton.appendChild(label);
  nextButton.appendChild(sub);
  nextButton.addEventListener('click',()=>{{
   const target=editionQuickData[index+1];
   if(!target||!target.articles.length)return;
   card.dataset.target=target.articles[0].id;
   showMobileArticle(card.dataset.target);
   renderSheet(index+1);
   sheetPanel.scrollTop=0;
  }});
  sheetList.appendChild(nextButton);
 }}
}}

function openEditionSheet(){{
 renderSheet(currentEdition);
 sheetDragging=false;
 sheetPanel.style.transition='';
 sheetPanel.style.transform='';
 backdrop.classList.add('open');
 mobileArticle.style.overflow='hidden';
}}

function closeEditionSheet(){{
 if(!backdrop.classList.contains('open'))return;
 sheetDragging=false;
 if(sheetHandle)sheetHandle.classList.remove('grabbing');
 backdrop.classList.remove('open');
 sheetPanel.style.transition='';
 sheetPanel.style.transform='';
 mobileArticle.style.overflow='auto';
}}

function sheetDragStart(event){{
 if(!backdrop.classList.contains('open'))return;
 if(event.target.closest('button'))return;
 if(event.button!==undefined&&event.button>0)return;
 sheetDragging=true;
 sheetStartY=event.clientY;
 sheetDelta=0;
 sheetStartT=Date.now();
 sheetPanel.style.transition='none';
 if(sheetHandle)sheetHandle.classList.add('grabbing');
 try{{event.currentTarget.setPointerCapture(event.pointerId)}}catch(error){{}}
}}

function sheetDragMove(event){{
 if(!sheetDragging)return;
 sheetDelta=Math.max(0,event.clientY-sheetStartY);
 sheetPanel.style.transform='translateY('+sheetDelta+'px)';
 if(sheetDelta>2&&event.cancelable)event.preventDefault();
}}

function sheetDragEnd(event){{
 if(!sheetDragging)return;
 sheetDragging=false;
 if(sheetHandle)sheetHandle.classList.remove('grabbing');
 sheetPanel.style.transition='';
 const height=sheetPanel.offsetHeight||1;
 const speed=sheetDelta/Math.max(1,Date.now()-sheetStartT);
 const shouldClose=sheetDelta>height*0.25||(sheetDelta>48&&speed>0.5);
 if(shouldClose){{
  closeEditionSheet();
 }}else{{
  sheetPanel.style.transform='';
 }}
}}

[sheetHandle,sheetTop].forEach(element=>{{
 if(!element)return;
 element.addEventListener('pointerdown',sheetDragStart);
 element.addEventListener('pointermove',sheetDragMove);
 element.addEventListener('pointerup',sheetDragEnd);
 element.addEventListener('pointercancel',sheetDragEnd);
}});

const goTopButton=dialog.querySelector('#goTopArticle');
function updateGoTop(){{
 goTopButton.classList.toggle('show',mobileArticle.scrollTop>150);
}}

const summaryBtnMobile=dialog.querySelector('#summaryBtnMobile');
const summaryCardMobile=dialog.querySelector('#summaryCardMobile');
const summaryCardBodyM=dialog.querySelector('#summaryCardBodyM');
function refreshSummaryMobile(){{
 if(!hasSummary||!summaryBtnMobile)return;
 const html=summaryHtmlFor(card.dataset.target);
 summaryBtnMobile.classList.toggle('show',Boolean(html));
 if(!html)summaryCardMobile.classList.remove('show');
}}
summaryBtnMobile.addEventListener('click',()=>{{
 const html=summaryHtmlFor(card.dataset.target);
 if(!html)return;
 summaryCardBodyM.innerHTML=html;
 summaryCardMobile.classList.toggle('show');
}});
dialog.querySelector('#closeSummaryCardMobile').addEventListener('click',()=>summaryCardMobile.classList.remove('show'));

showMobileArticle(card.dataset.target);
mobileArticle.addEventListener('scroll',updateGoTop,{{passive:true}});
function closeArticleDialog(){{dialog.close();dialog.remove()}}
dialog.querySelector('#closeArticle').addEventListener('click',closeArticleDialog);
dialog.querySelector('#openEditionSheet').addEventListener('click',openEditionSheet);
goTopButton.addEventListener('click',()=>{{mobileArticle.scrollTo({{top:0,behavior:'smooth'}})}});
dialog.querySelector('#closeEditionSheet').addEventListener('click',closeEditionSheet);
backdrop.addEventListener('click',event=>{{if(event.target===backdrop)closeEditionSheet()}});

let swipeStartX=0,swipeStartY=0,swipeStartT=0,swipeActive=false,swipeMode=false;
function resetSwipe(){{dialog.style.transition='';dialog.style.transform='';}}
dialog.addEventListener('touchstart',event=>{{
 if(event.touches.length!==1)return;
 if(backdrop.classList.contains('open'))return;
 swipeActive=true;swipeMode=false;
 swipeStartX=event.touches[0].clientX;
 swipeStartY=event.touches[0].clientY;
 swipeStartT=Date.now();
 dialog.style.transition='none';
}},{{passive:true}});
dialog.addEventListener('touchmove',event=>{{
 if(!swipeActive)return;
 const touch=event.touches[0];
 if(!touch)return;
 const deltaX=touch.clientX-swipeStartX;
 const deltaY=touch.clientY-swipeStartY;
 if(!swipeMode){{
  if(Math.abs(deltaX)<12)return;
  if(Math.abs(deltaX)<=Math.abs(deltaY)*1.2){{swipeActive=false;resetSwipe();return;}}
  swipeMode=true;
 }}
 if(event.cancelable)event.preventDefault();
 dialog.style.transform='translateX('+(deltaX<0?deltaX:Math.min(28,deltaX*0.35))+'px)';
}},{{passive:false}});
dialog.addEventListener('touchend',event=>{{
 const wasSwiping=swipeMode;
 swipeActive=false;swipeMode=false;
 if(!wasSwiping){{resetSwipe();return;}}
 const touch=event.changedTouches[0];
 const endX=touch?touch.clientX:swipeStartX;
 const deltaX=endX-swipeStartX;
 const elapsed=Math.max(1,Date.now()-swipeStartT);
 const velocity=deltaX/elapsed;
 if(deltaX<-90||velocity<-0.5){{
  dialog.style.transition='transform .22s ease-out';
  dialog.style.transform='translateX(-100%)';
  window.setTimeout(()=>{{resetSwipe();closeArticleDialog();}},210);
 }}else{{
  dialog.style.transition='transform .24s cubic-bezier(.32,.72,0,1)';
  dialog.style.transform='translateX(0)';
 }}
}},{{passive:true}});
dialog.addEventListener('touchcancel',()=>{{swipeActive=false;swipeMode=false;resetSwipe();}},{{passive:true}});
}}));
document.querySelectorAll('img').forEach(img=>{{
 img.addEventListener('error',()=>{{
  const figure=img.closest('figure');
  if(figure){{figure.remove();return}}
  const wrapper=img.closest('.card-image');
  if(wrapper){{wrapper.innerHTML='<div class="no-image">澳門日報</div>'}}
 }});
}});
if('serviceWorker' in navigator)window.addEventListener('load',()=>navigator.serviceWorker.register('./sw.js').catch(()=>{{}}));
</script>
</body>
</html>""".format(
        date=date_text,
        desktop_html="".join(desktop),
        panels="".join(article_panels),
        cards_html="".join(cards),
        edition_quick_data=json.dumps(mobile_editions, ensure_ascii=False),
        auth_salt_b64=auth_salt_b64,
        auth_hash_b64=auth_hash_b64,
        auth_iterations=auth_iterations,
        auth_ttl_ms=AUTH_TTL_DAYS * 24 * 60 * 60 * 1000,
        summary_flag="1" if has_summary else "0",
    )
    with open(HTML_FILE, "w", encoding="utf-8") as handle:
        handle.write(html)


def png_chunk(chunk_type, data):
    chunk = struct.pack(">I", len(data)) + chunk_type + data
    return chunk + struct.pack(">I", zlib.crc32(chunk_type + data) & 0xFFFFFFFF)


def make_icon(size, path, inset=0.0):
    """產生方形 PNG 圖示：紅色底加白色報紙版面圖案（純 Python 逐像素輸出 PNG，不用 SVG／字型）。

    inset：圖案四周留白比例；maskable 需要安全區，避免被裁成圓形時切掉圖案。
    底色一律不透明，因為 iOS 的 apple-touch-icon 不接受透明底。
    """
    background = (176, 27, 38, 255)
    paper = (255, 255, 255, 255)
    masthead = (176, 27, 38, 255)
    rule = (168, 176, 184, 255)
    margin = inset * size
    box = size - margin * 2
    radius = 0.07
    rules = ((0.40, 0.64), (0.48, 0.64), (0.56, 0.64), (0.64, 0.34))
    rule_height = 0.045
    raw = bytearray()
    for y in range(size):
        raw.append(0)
        v = (y + 0.5 - margin) / box
        for x in range(size):
            u = (x + 0.5 - margin) / box
            pixel = background
            if 0.0 <= u < 1.0 and 0.0 <= v < 1.0 and 0.10 <= u < 0.90 and 0.14 <= v < 0.86:
                cx = min(max(u, 0.10 + radius), 0.90 - radius)
                cy = min(max(v, 0.14 + radius), 0.86 - radius)
                if (u - cx) ** 2 + (v - cy) ** 2 <= radius * radius:
                    pixel = paper
                    if 0.18 <= u < 0.82 and 0.22 <= v < 0.32:
                        pixel = masthead
                    else:
                        for rule_top, rule_width in rules:
                            if rule_top <= v < rule_top + rule_height and 0.18 <= u < 0.18 + rule_width:
                                pixel = rule
                                break
            raw.extend(pixel)
    signature = b"\x89PNG\r\r\n\x1a\n"
    signature = b"\x89PNG\r\n\x1a\n"
    png = signature
    png += png_chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
    png += png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += png_chunk(b"IEND", b"")
    with open(path, "wb") as handle:
        handle.write(png)


def generate_pwa():
    make_icon(192, os.path.join(SCRIPT_DIR, "icon-192.png"))
    make_icon(512, os.path.join(SCRIPT_DIR, "icon-512.png"))
    make_icon(512, os.path.join(SCRIPT_DIR, "icon-maskable-512.png"), inset=0.13)
    make_icon(180, os.path.join(SCRIPT_DIR, "apple-touch-icon-180.png"))
    manifest = {
        "id": "./",
        "name": "澳門日報",
        "short_name": "澳門日報",
        "description": "澳門日報按日期版面閱讀：版面目錄、內文與版面預覽",
        "start_url": "./index.html",
        "scope": "./",
        "display": "standalone",
        "display_override": ["standalone", "minimal-ui"],
        "orientation": "any",
        "background_color": "#f4f6f8",
        "theme_color": "#174a73",
        "lang": "zh-Hant-MO",
        "dir": "ltr",
        "categories": ["news", "books"],
        "prefer_related_applications": False,
        "icons": [
            {"src": "icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            {"src": "apple-touch-icon-180.png", "sizes": "180x180", "type": "image/png", "purpose": "any"},
        ],
    }
    with open(os.path.join(SCRIPT_DIR, "manifest.json"), "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    sw = """const CACHE='mdaily2026-v2';
const ASSETS=['./','./index.html','./manifest.json','./icon-192.png','./icon-512.png','./icon-maskable-512.png','./apple-touch-icon-180.png'];
self.addEventListener('install',e=>e.waitUntil(caches.open(CACHE).then(c=>c.addAll(ASSETS)).then(()=>self.skipWaiting())));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!==CACHE).map(k=>caches.delete(k))).then(()=>self.clients.claim()))));
self.addEventListener('fetch',e=>{
 if(e.request.method!=='GET')return;
 e.respondWith(fetch(e.request).then(r=>{const copy=r.clone();caches.open(CACHE).then(c=>c.put(e.request,copy)).catch(()=>{});return r}).catch(()=>caches.match(e.request).then(hit=>hit||caches.match('./index.html'))));
});
"""
    with open(os.path.join(SCRIPT_DIR, "sw.js"), "w", encoding="utf-8") as handle:
        handle.write(sw)


def main():
    args = parse_args()
    target_date = get_target_date(args.date)
    os.makedirs(DATA_DIR, exist_ok=True)
    cache = load_cache()
    log("開始抓取澳門日報 {}".format(target_date.isoformat()))
    try:
        _, editions = scrape_day(target_date, cache)
        article_count = sum(len(edition["articles"]) for edition in editions)
        if os.environ.get("MDAILY_TRACK_FETCH") == "1":
            record_fetch_log(target_date, article_count)
        if os.environ.get("MDAILY_SUMMARIZE") == "1":
            try:
                import summarize_mdaily

                summarize_mdaily.run()
            except Exception as error:
                log("AI 摘要步驟略過：{}".format(error))
        generate_html(target_date, editions)
        generate_pwa()
        log("完成：{} 個版面，{} 篇新聞".format(len(editions), article_count))
        return 0
    except Exception as error:
        log("抓取失敗: {}".format(error))
        return 1


if __name__ == "__main__":
    sys.exit(main())
