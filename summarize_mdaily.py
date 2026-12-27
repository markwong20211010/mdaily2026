"""為澳門日報每篇文章產生 AI 摘要，輸出 data/summaries.json 供 index.html 使用。

設計說明：
- 本站是 GitHub Pages 靜態站，瀏覽器端不能呼叫 Copilot SDK 或任何需要金鑰的模型，
  因此摘要一律在「抓取階段」離線產生（本機或 GitHub Actions），頁面只負責顯示。
- 這裡用 OpenAI 兼容的 chat/completions 介面，任何兼容服務都可以（DeepSeek、OpenAI、
  Gemini 的 OpenAI 兼容層、OpenRouter、自建代理）；換服務只要改 base url 與 model。
- 注意：GitHub Models（models.github.ai）已於 2026-07-30 全面停用，不要再指向它。

用法（本機）：
    setx MDAILY_LLM_TOKEN "你的金鑰"      # 只需設定一次，或每個 cmd 用 set
    C:\\Application\\python\\python.exe summarize_mdaily.py --limit 40

用法（GitHub Actions）：
    workflow 設 MDAILY_SUMMARIZE=1 與 MDAILY_LLM_TOKEN，由 fetch_mdaily.py 在
    抓取後、生成 HTML 前自動呼叫 run()。

環境變數：
    MDAILY_LLM_TOKEN     API 金鑰；沒有時直接結束，不會令抓取失敗
    MDAILY_LLM_BASE_URL  預設 https://api.deepseek.com/v1
    MDAILY_LLM_MODEL     預設 deepseek-flash
    MDAILY_LLM_LIMIT     單次最多處理篇數，預設 40
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta

import requests

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, "data")
CACHE_FILE = os.path.join(DATA_DIR, "article_cache.json")
SUMMARY_FILE = os.path.join(DATA_DIR, "summaries.json")

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL = "deepseek-flash"
MAX_CHARS = 1800

SYSTEM_PROMPT = (
    "你是澳門日報的新聞編輯助手。請用繁體中文（澳門用語）為讀者提煉一篇新聞。"
    "只輸出一個 JSON 物件，不要加任何解釋或 Markdown 標記，格式為："
    '{"summary": "核心摘要，100 字內，客觀陳述事實", '
    '"points": ["關鍵重點1", "關鍵重點2", "關鍵重點3"], '
    '"tags": ["分類標籤", "地區或機構"]}'
    "要點每條 25 字內；標籤 3 至 5 個，每個 2 至 6 字。不要編造原文沒有的數字或人物。"
)


def log(message):
    print("[summary] {}".format(message), flush=True)


def macau_now():
    return datetime.now(timezone(timedelta(hours=8)))


def get_token():
    return (os.environ.get("MDAILY_LLM_TOKEN") or "").strip()


def article_text(article, limit=MAX_CHARS):
    parts = [article.get("title", "")]
    for element in article.get("elements", []):
        if element.get("type") == "text" and element.get("text"):
            parts.append(element["text"])
    text = "\n".join(part for part in parts if part).strip()
    return text[:limit]


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception as error:
        log("讀取 {} 失敗：{}".format(path, error))
        return default


def parse_model_json(content):
    if not content:
        return None
    text = content.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except Exception:
        return None


def normalize(data):
    if not isinstance(data, dict):
        return None
    summary = str(data.get("summary") or "").strip()
    if not summary:
        return None
    points = [str(item).strip() for item in (data.get("points") or []) if str(item).strip()][:4]
    tags = [str(item).strip().lstrip("#") for item in (data.get("tags") or []) if str(item).strip()][:6]
    return {
        "summary": summary[:200],
        "points": [point[:60] for point in points],
        "tags": [tag[:12] for tag in tags],
    }


def summarize_one(title, text, token, base_url, model):
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "標題：{}\n\n正文：\n{}".format(title, text)},
        ],
        "temperature": 0.2,
        "max_tokens": 500,
    }
    response = requests.post(
        base_url.rstrip("/") + "/chat/completions",
        headers={
            "Authorization": "Bearer {}".format(token),
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        json=payload,
        timeout=90,
    )
def call_model(title, text, token, base_url, model, strict=False):
    """呼叫模型並回傳原始文字內容（content），解析交給呼叫方。"""
    system = SYSTEM_PROMPT
    if strict:
        system += " 這次務必只輸出一個完整、可被 json.loads 解析的 JSON 物件，不要 Markdown 圍欄。"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": "標題：{}\n\n正文：\n{}".format(title, text)},
        ],
        "temperature": 0.2 if not strict else 0,
        "max_tokens": 1000,
        "response_format": {"type": "json_object"},
    }
    response = requests.post(
        base_url.rstrip("/") + "/chat/completions",
        headers={
            "Authorization": "Bearer {}".format(token),
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        json=payload,
        timeout=90,
    )
    if response.status_code != 200:
        raise RuntimeError("API {}：{}".format(response.status_code, response.text[:200]))
    try:
        body = response.json()
    except Exception:
        raise RuntimeError("回應不是 JSON（status={} type={}）：{}".format(
            response.status_code, response.headers.get("content-type"), (response.text or "")[:200]
        ))
    return (body.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""


def summarize_one(title, text, token, base_url, model):
    """先正常請求，解析失敗再用嚴格提示重試一次。"""
    content = ""
    try:
        content = call_model(title, text, token, base_url, model)
    except Exception:
        raise
    result = normalize(parse_model_json(content))
    if result:
        return result, content
    content = call_model(title, text, token, base_url, model, strict=True)
    return normalize(parse_model_json(content)), content


def run(limit=None, force=False, model=None, base_url=None):
    """為快取內尚未有摘要的文章產生摘要，回傳本次新增數量。"""
    token = get_token()
    if not token:
        raise RuntimeError("未設定 MDAILY_LLM_TOKEN（或 GITHUB_TOKEN），已跳過 AI 摘要")
    model = model or os.environ.get("MDAILY_LLM_MODEL") or DEFAULT_MODEL
    base_url = base_url or os.environ.get("MDAILY_LLM_BASE_URL") or DEFAULT_BASE_URL
    if limit is None:
        limit = int(os.environ.get("MDAILY_LLM_LIMIT") or 40)

    cache = load_json(CACHE_FILE, {})
    articles = cache.get("articles") or {}
    if not articles:
        log("快取沒有文章，先跑 fetch_mdaily.py")
        return 0

    store = load_json(SUMMARY_FILE, {})
    if not isinstance(store, dict):
        store = {}
    existing = store.get("articles") if isinstance(store.get("articles"), dict) else {}

    pending = []
    for url, article in articles.items():
        if article.get("failed"):
            continue
        if not force and existing.get(url, {}).get("summary"):
            continue
        text = article_text(article)
        if len(text) < 60:
            continue
        pending.append((url, article.get("title", ""), text))

    pending.sort(key=lambda item: item[0], reverse=True)  # 較新的文章優先
    pending = pending[: max(0, limit)]
    if not pending:
        log("沒有需要摘要的文章")
        return 0

    log("準備摘要 {} 篇（model={}）".format(len(pending), model))
    added = 0
    unparsed = 0
    for index, (url, title, text) in enumerate(pending, 1):
        raw = ""
        try:
            result, raw = summarize_one(title, text, token, base_url, model)
        except Exception as error:
            log("[{}/{}] 失敗：{}".format(index, len(pending), error))
            if "401" in str(error) or "403" in str(error):
                log("憑證被拒，停止本輪摘要")
                break
            time.sleep(1.5)
            continue
        if not result:
            unparsed += 1
            log("[{}/{}] 回應無法解析，略過：{} ｜開頭={}".format(
                index, len(pending), title[:20], (raw or "")[:110].replace("\n", " ")
            ))
            continue
        result["model"] = model
        result["updated_at"] = macau_now().isoformat(timespec="seconds")
        existing[url] = result
        added += 1
        log("[{}/{}] {}".format(index, len(pending), title[:24]))
        time.sleep(0.4)

    # 只保留快取仍在的文章，避免檔案無限增長
    pruned = {url: item for url, item in existing.items() if url in articles}
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SUMMARY_FILE, "w", encoding="utf-8") as handle:
        json.dump(
            {
                "version": 1,
                "model": model,
                "updated_at": macau_now().isoformat(timespec="seconds"),
                "articles": pruned,
            },
            handle,
            ensure_ascii=False,
            indent=2,
        )
    log("完成：新增 {} 篇，無法解析 {} 篇，檔案共 {} 篇".format(added, unparsed, len(pruned)))
    return added


def probe(model=None, base_url=None):
    """診斷用：對多個候選請求組合逐一探測，印出狀態、內容類型、回應開頭與標頭。"""
    token = get_token()
    if not token:
        log("沒有 token，無法探測")
        return
    model = model or os.environ.get("MDAILY_LLM_MODEL") or DEFAULT_MODEL
    base = (base_url or os.environ.get("MDAILY_LLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    chat = base + "/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "回覆兩個字：測試"}],
        "max_tokens": 20,
    }
    basic = {"Authorization": "Bearer {}".format(token), "Content-Type": "application/json", "Accept": "application/vnd.github+json"}
    with_version = dict(basic)
    with_version["X-GitHub-Api-Version"] = "2022-11-28"
    with_ua = dict(basic)
    with_ua["User-Agent"] = "mdaily2026/1.0"
    cases = [
        ("POST 基本", "POST", chat, basic, payload),
        ("POST 加 API 版本標頭", "POST", chat, with_version, payload),
        ("POST 加 User-Agent", "POST", chat, with_ua, payload),
        ("GET /inference/models", "GET", base + "/inference/models", basic, None),
        ("GET /catalog/models", "GET", "https://models.github.ai/catalog/models", basic, None),
        ("GET 根路徑", "GET", base, basic, None),
    ]
    log("model={} token_prefix={} token_len={}".format(model, token[:4], len(token)))
    for label, method, url, headers, data in cases:
        try:
            if method == "GET":
                response = requests.get(url, headers=headers, timeout=45)
            else:
                response = requests.post(url, headers=headers, json=data, timeout=60)
            body = response.text or ""
            log("[{}] status={} type={} len={} url={}".format(
                label, response.status_code, response.headers.get("content-type"), len(body), response.url
            ))
            log("  body=" + body[:200].replace("\n", " "))
            if label == "POST 基本":
                log("  headers=" + "; ".join("{}:{}".format(k, v) for k, v in list(response.headers.items())[:12]))
        except Exception as error:
            log("[{}] 例外：{}".format(label, type(error).__name__))


def main():
    parser = argparse.ArgumentParser(description="為澳門日報文章產生 AI 摘要")
    parser.add_argument("--limit", type=int, default=None, help="單次最多處理篇數，預設 40")
    parser.add_argument("--force", action="store_true", help="忽略既有摘要，全部重做")
    parser.add_argument("--model", help="覆寫模型名稱")
    parser.add_argument("--base-url", help="覆寫 API base url")
    parser.add_argument("--probe", action="store_true", help="只發一個測試請求，印出狀態與回應，用來排查授權")
    args = parser.parse_args()
    if args.probe:
        probe(model=args.model, base_url=args.base_url)
        return 0
    try:
        run(limit=args.limit, force=args.force, model=args.model, base_url=args.base_url)
        return 0
    except Exception as error:
        log("中止：{}".format(error))
        return 1


if __name__ == "__main__":
    sys.exit(main())
