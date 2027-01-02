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

環境變數（免費平台優先，設哪個用哪個，一個都沒有就跳過摘要）：
    QINIU_API_KEY         七牛雲 Conatus 免費（實名後每日 1 億 Token，活動到 2027-01-31）
    MODELSCOPE_API_KEY    ModelScope 魔搭免費推理（每日約 2000 次）
    ZHIPU_API_KEY         智譜 BigModel（GLM-4.7-Flash 免費）
    GEMINI_API_KEY        Google AI Studio 免費層
    OPENKYLIN_API_KEY     openKylin Token 中心（每日簽到送 Token）
    SILICONFLOW_API_KEY   硅基流動（僅部分型號免費）
    OPENROUTER_API_KEY    OpenRouter（可用 :free 模型）
    GROQ_API_KEY          GroqCloud 免費層（澳門被 Cloudflare 攔，排最後）
    MDAILY_LLM_TOKEN      通用金鑰（配合 MDAILY_LLM_PROVIDER 指定平台時用）
    MDAILY_LLM_PROVIDER   指定平台：qiniu / modelscope / zhipu / gemini / openkylin / siliconflow / openrouter / deepseek / llm7 / groq
    MDAILY_LLM_BASE_URL   只在要接自建代理或未列出的兼容服務時填（填了就優先用它）
    MDAILY_LLM_MODEL      覆寫模型名稱
    MDAILY_LLM_LIMIT      單次最多處理篇數，預設 40

多個平台同時設了金鑰時按 qiniu → modelscope → zhipu → gemini → openkylin → siliconflow → openrouter → deepseek → llm7 → groq 的次序試用，
某個平台金鑰被拒、額度用完或連不上就自動切換到下一個，不會中斷整批摘要。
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

# 免費／低成本服務預設值：換平台只需提供對應的 key（或用 MDAILY_LLM_PROVIDER 指定）
PROVIDERS = {
    "qiniu": {
        "base": "https://openai.qiniu.com/v1",
        "model": "qiniu/conatus-free",
        "keys": ["QINIU_API_KEY", "MDAILY_LLM_TOKEN"],
    },
    "modelscope": {
        "base": "https://api-inference.modelscope.cn/v1",
        "model": "ZhipuAI/GLM-4.7-Flash",
        "keys": ["MODELSCOPE_API_KEY", "MDAILY_LLM_TOKEN"],
    },
    "zhipu": {
        "base": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4.7-flash",
        "keys": ["ZHIPU_API_KEY", "MDAILY_LLM_TOKEN"],
    },
    "openkylin": {
        "base": "https://llm-gateway.openkylin.top/v1",
        "model": "qwen3.8-max",
        "keys": ["OPENKYLIN_API_KEY", "MDAILY_LLM_TOKEN"],
    },
    "gemini": {
        "base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash-lite",
        "keys": ["GEMINI_API_KEY", "MDAILY_LLM_TOKEN"],
    },
    "siliconflow": {
        "base": "https://api.siliconflow.cn/v1",
        "model": "THUDM/GLM-Z1-9B-0414",
        "keys": ["SILICONFLOW_API_KEY", "MDAILY_LLM_TOKEN"],
    },
    "groq": {
        "base": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-20b",
        "keys": ["GROQ_API_KEY", "MDAILY_LLM_TOKEN"],
    },
    "openrouter": {
        "base": "https://openrouter.ai/api/v1",
        "model": "deepseek/deepseek-chat-v3.1:free",
        "keys": ["OPENROUTER_API_KEY", "MDAILY_LLM_TOKEN"],
    },
    "deepseek": {
        "base": DEFAULT_BASE_URL,
        "model": "deepseek-flash",
        "keys": ["DEEPSEEK_API_KEY", "MDAILY_LLM_TOKEN"],
    },
    "llm7": {
        "base": "https://api.llm7.io/v1",
        "model": "default",
        "keys": ["LLM7_API_KEY"],
    },
}
# 中國／澳門網絡可用、額度大的排前面；groq 在澳門被 Cloudflare 攔，排最後
PROVIDER_ORDER = ["qiniu", "modelscope", "zhipu", "gemini", "openkylin", "siliconflow", "openrouter", "deepseek", "llm7", "groq"]
KEY_ENV_NAMES = [
    "QINIU_API_KEY", "MODELSCOPE_API_KEY", "ZHIPU_API_KEY", "OPENKYLIN_API_KEY",
    "GEMINI_API_KEY", "SILICONFLOW_API_KEY", "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY", "GROQ_API_KEY", "LLM7_API_KEY", "MDAILY_LLM_TOKEN",
]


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


def env_key(names):
    for name in names:
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    return ""


def build_candidates(model=None, base_url=None):
    """回傳可用的服務清單 [{provider, base, model, token}]，按優先次序排列。

    規則：
    - 明確給了 --base-url（或 MDAILY_LLM_BASE_URL）就只試那個服務，用 MDAILY_LLM_TOKEN 或任一金鑰；
    - 設了 MDAILY_LLM_PROVIDER 就只用該平台；
    - 否則按 PROVIDER_ORDER 依次收集「有金鑰」的平台，llm7 免金鑰排在最後。
    """
    env_base = (base_url or os.environ.get("MDAILY_LLM_BASE_URL") or "").strip()
    env_model = (model or os.environ.get("MDAILY_LLM_MODEL") or "").strip()
    explicit = (os.environ.get("MDAILY_LLM_PROVIDER") or "").strip().lower()

    if env_base:
        return [{
            "provider": explicit or "custom",
            "base": env_base,
            "model": env_model or DEFAULT_MODEL,
            "token": env_key(["MDAILY_LLM_TOKEN"] + KEY_ENV_NAMES),
        }]

    names = [explicit] if explicit in PROVIDERS else PROVIDER_ORDER
    candidates = []
    for name in names:
        preset = PROVIDERS[name]
        keys = list(preset["keys"])
        # 沒指定平台時，通用金鑰只用於 deepseek，免得拿別家的 key 去打七牛／魔搭白交 401
        if not explicit and name != "deepseek":
            keys = [k for k in keys if k != "MDAILY_LLM_TOKEN"]
        token = env_key(keys)
        # llm7 免金鑰但額度極緊，只有明確指定或提供 LLM7_API_KEY 時才用
        if not token and not (name == "llm7" and explicit == "llm7"):
            continue
        candidates.append({
            "provider": name,
            "base": preset["base"],
            "model": env_model or preset["model"],
            "token": token,
        })
    return candidates


def is_service_error(message):
    """金鑰被拒、額度用完、連不上 → 換服務；其他錯誤只跳過這一篇。"""
    text = (message or "").lower()
    for marker in ("401", "403", "429", "quota", "invalid api key", "not valid", "unauthorized", "connection", "timed out", "timeout", "getaddrinfo", "ssl"):
        if marker in text:
            return True
    return False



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
    """為快取內尚未有摘要的文章產生摘要，回傳本次新增數量。

    服務不可用（金鑰被拒／額度用完／連不上）會自動切換到下一個平台。
    """
    candidates = build_candidates(model=model, base_url=base_url)
    if not candidates:
        raise RuntimeError(
            "未設定任何 AI 服務金鑰，已跳過 AI 摘要。"
            "請在 repo secrets 加 GEMINI_API_KEY、SILICONFLOW_API_KEY 或 OPENROUTER_API_KEY 其中一個"
            "（或用 MDAILY_LLM_TOKEN 配合 MDAILY_LLM_PROVIDER）"
        )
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

    log("準備摘要 {} 篇；候選服務：{}".format(
        len(pending), " → ".join("{}（{}）".format(c["provider"], c["model"]) for c in candidates)
    ))
    added = 0
    unparsed = 0
    current = 0
    used = {}

    for index, (url, title, text) in enumerate(pending, 1):
        while current < len(candidates):
            cand = candidates[current]
            try:
                result, raw = summarize_one(title, text, cand["token"], cand["base"], cand["model"])
            except Exception as error:
                message = str(error)
                log("[{}/{}] {} 失敗：{}".format(index, len(pending), cand["provider"], message))
                if is_service_error(message):
                    current += 1
                    nxt = candidates[current]["provider"] if current < len(candidates) else "（沒有其他服務）"
                    log("切換服務 → {}".format(nxt))
                    continue
                time.sleep(1.5)
                break
            if not result:
                unparsed += 1
                log("[{}/{}] 回應無法解析，略過：{} ｜開頭={}".format(
                    index, len(pending), title[:20], (raw or "")[:110].replace("\n", " ")
                ))
                break
            result["model"] = cand["model"]
            result["provider"] = cand["provider"]
            result["updated_at"] = macau_now().isoformat(timespec="seconds")
            existing[url] = result
            used[cand["provider"]] = used.get(cand["provider"], 0) + 1
            added += 1
            log("[{}/{}] {}（{}）".format(index, len(pending), title[:24], cand["provider"]))
            time.sleep(0.4)
            break
        else:
            log("所有候選服務都不可用，停止本輪摘要")
            break

    # 只保留快取仍在的文章，避免檔案無限增長
    pruned = {url: item for url, item in existing.items() if url in articles}
    top_provider = max(used, key=used.get) if used else ""
    top_model = next((c["model"] for c in candidates if c["provider"] == top_provider), "")
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SUMMARY_FILE, "w", encoding="utf-8") as handle:
        json.dump(
            {
                "version": 1,
                "provider": top_provider,
                "model": top_model,
                "updated_at": macau_now().isoformat(timespec="seconds"),
                "articles": pruned,
            },
            handle,
            ensure_ascii=False,
            indent=2,
        )
    log("完成：新增 {} 篇，無法解析 {} 篇，檔案共 {} 篇{}".format(
        added, unparsed, len(pruned),
        "（" + "、".join("{} {}".format(k, v) for k, v in used.items()) + "）" if used else ""
    ))
    return added


def probe(model=None, base_url=None):
    """診斷用：依次探測每個候選服務，印出狀態與回應開頭，找出哪一個真的能用。"""
    candidates = build_candidates(model=model, base_url=base_url)
    if not candidates:
        log("沒有任何候選服務：先設定 GEMINI_API_KEY / SILICONFLOW_API_KEY / OPENROUTER_API_KEY 或 MDAILY_LLM_TOKEN")
        return
    for cand in candidates:
        label = "{}（{}）".format(cand["provider"], cand["model"])
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if cand["token"]:
            headers["Authorization"] = "Bearer {}".format(cand["token"])
        payload = {
            "model": cand["model"],
            "messages": [{"role": "user", "content": "回覆兩個字：測試"}],
            "max_tokens": 20,
        }
        try:
            response = requests.post(cand["base"].rstrip("/") + "/chat/completions",
                                     headers=headers, json=payload, timeout=60)
            body = (response.text or "").replace("\n", " ")[:200]
            log("{} status={} key={} body={}".format(
                label, response.status_code,
                "有" if cand["token"] else "無", body
            ))
        except Exception as error:
            log("{} 例外：{} {}".format(label, type(error).__name__, str(error)[:120]))


def main():
    parser = argparse.ArgumentParser(description="為澳門日報文章產生 AI 摘要")
    parser.add_argument("--limit", type=int, default=None, help="單次最多處理篇數，預設 40")
    parser.add_argument("--force", action="store_true", help="忽略既有摘要，全部重做")
    parser.add_argument("--model", help="覆寫模型名稱")
    parser.add_argument("--base-url", help="覆寫 API base url")
    parser.add_argument("--probe", action="store_true", help="只探測各候選服務能不能用（會逐一印出狀態）")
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
