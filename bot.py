from google import genai
from google.genai import types
from playwright.sync_api import sync_playwright
import requests
import base64
import html
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# ================= تنظیمات اصلی =================
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
BALE_BOT_TOKEN = os.environ.get("BALE_BOT_TOKEN")

MODELS_PRIORITY = ["gemini-helium", "gemini-3.5-flash-lite"]
TELEGRAM_CHANNEL_ID = "@shetabafza"
BALE_CHANNEL_ID = "@shetabafza_ir"

TOPICS_FILE = "topics.json"
STATE_FILE = "state.json"
CARD_TEMPLATE_FILE = "card.html"
LOGO_FILE = "logo.png"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
# ===============================================


def check_env():
    missing = [
        name for name, val in [
            ("GEMINI_API_KEY", GEMINI_API_KEY),
            ("TELEGRAM_BOT_TOKEN", TELEGRAM_BOT_TOKEN),
            ("BALE_BOT_TOKEN", BALE_BOT_TOKEN),
        ] if not val
    ]
    if missing:
        print(f"❌ سکرت‌های گمشده در گیت‌هاب: {', '.join(missing)}")
        sys.exit(1)


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"used_topic_ids": [], "sent_news_links": [], "last_run": None}


def save_state(state):
    state["sent_news_links"] = state["sent_news_links"][-200:]
    state["last_run"] = datetime.now(timezone.utc).isoformat()
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def get_logo_html(pill=False):
    if os.path.exists(LOGO_FILE):
        with open(LOGO_FILE, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("utf-8")
        img = f'<img src="data:image/png;base64,{b64}" alt="SHETABAFZA" />'
        return f'<div class="news-logo-pill">{img}</div>' if pill else img
    return '<span class="logo-fallback">SHETABAFZA</span>'


def render_card_png(inner_html):
    with open(CARD_TEMPLATE_FILE, "r", encoding="utf-8") as f:
        template = f.read()
    full_html = template.replace("__CONTENT__", inner_html)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1080})
        page.set_content(full_html, wait_until="networkidle")
        png_bytes = page.screenshot(type="png")
        browser.close()
    return png_bytes


def build_edu_card(pillar, card_headline, card_key_point):
    inner = f"""
    <div class="edu-card">
      <div class="top-bar"></div>
      <div class="header">
        <div class="badge">{html.escape(pillar)}</div>
        <div class="logo-wrap">{get_logo_html(pill=False)}</div>
      </div>
      <div class="main-content">
        <div class="headline">{html.escape(card_headline)}</div>
        <div class="key-box">{html.escape(card_key_point)}</div>
      </div>
      <div class="footer">
        <span>shetabafza.ir</span>
        <span class="handle">{TELEGRAM_CHANNEL_ID}</span>
      </div>
    </div>
    """
    return render_card_png(inner)


def build_news_card(source_name, short_headline, bg_image_bytes):
    b64_bg = base64.b64encode(bg_image_bytes).decode("utf-8")
    inner = f"""
    <div class="news-card">
      <img class="news-bg" src="data:image/jpeg;base64,{b64_bg}" alt="news" />
      <div class="news-overlay">
        <div class="news-top">
          <div class="news-badge">تحلیل خبر • {html.escape(source_name)}</div>
          {get_logo_html(pill=True)}
        </div>
        <div>
          <div class="news-title">{html.escape(short_headline)}</div>
          <div class="news-footer">
            <span>shetabafza.ir</span>
            <span class="news-handle">{TELEGRAM_CHANNEL_ID}</span>
          </div>
        </div>
      </div>
    </div>
    """
    return render_card_png(inner)


def call_gemini_json(prompt, max_retries=2):
    client = genai.Client(api_key=GEMINI_API_KEY)

    for model_name in MODELS_PRIORITY:
        for attempt in range(1, max_retries + 1):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json"
                    ),
                )
                data = json.loads(response.text)
                print(f"✅ مدل استفاده‌شده: {model_name} (تلاش {attempt})")
                return data
            except Exception as e:
                err_text = str(e)
                err_upper = err_text.upper()
                print(f"❌ خطا در مدل {model_name} (تلاش {attempt}/{max_retries}): {err_text}")

                # خطای دائمی (مثل 404 NOT_FOUND): فوراً سراغ مدل بعدی برو
                if "404" in err_upper or "NOT_FOUND" in err_upper:
                    print(f"⏭ خطای دائمی در {model_name}؛ انتقال فوری به مدل بعدی...")
                    break

                # خطای موقت سرور (503 / UNAVAILABLE / 429): مکث ۳ ثانیه‌ای و تلاش مجدد
                if any(code in err_upper for code in ["503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED"]):
                    if attempt < max_retries:
                        print(f"⏳ خطای موقت در {model_name}؛ مکث ۳ ثانیه‌ای قبل از تلاش مجدد...")
                        time.sleep(3)
                        continue
                    print(f"⏭ سهمیه تلاش برای {model_name} تمام شد؛ انتقال به مدل بعدی...")
                    break

                # سایر خطاها (مثل JSON ناقص): یک بار دیگر تلاش و سپس انتقال به مدل بعدی
                if attempt < max_retries:
                    time.sleep(3)
                else:
                    break

    print("❌ هیچ‌کدام از مدل‌های لیست MODELS_PRIORITY پاسخ موفق برنگرداندند.")
    return None


def review_content(caption, card_headline, kind="edu"):
    prompt = f"""
    تو سردبیر سخت‌گیر کنترل کیفیت کانال دیجیتال مارکتینگ 'شتاب‌افزا' هستی.
    محتوای زیر را برای نوع «{kind}» بررسی کن:

    تیتر کارت: {card_headline}
    کپشن: {caption}

    معیارهای رد کردن:
    1. استفاده از اصطلاحات فنی سنگین و غیرضروری (مثل کراولر، اسکیما، سئو تکنیکال، هاست، سرور)
    2. وجود داستان خیالی، اغراق، شعار تبلیغاتی پوچ یا کلمات عاشقانه
    3. کلی‌گویی بدون نکته عملی مشخص
    4. غلط املایی فاحش یا لحن مصنوعی و ترجمه‌زده

    خروجی فقط JSON زیر باشد:
    {{
      "approved": true,
      "score": 8,
      "reason": "توضیح کوتاه فارسی در یک جمله"
    }}
    """
    verdict = call_gemini_json(prompt, max_retries=2)
    if not verdict:
        return False, "داور در دسترس نبود"
    approved = bool(verdict.get("approved")) and int(verdict.get("score", 0)) >= 7
    return approved, str(verdict.get("reason", ""))


def pick_next_topic(state):
    with open(TOPICS_FILE, "r", encoding="utf-8") as f:
        topics = json.load(f)

    used = set(state.get("used_topic_ids", []))
    remaining = [t for t in topics if t["id"] not in used]
    if not remaining:
        state["used_topic_ids"] = []
        remaining = topics
    return remaining[0]


def generate_edu_with_gate(topic_item):
    feedback = ""
    for attempt in range(2):
        prompt = f"""
        تو استراتژیست دیجیتال مارکتینگ کانال 'شتاب‌افزا' هستی.
        مخاطب: صاحبان پیج‌های اینستاگرامی، کانال‌های فروشگاهی و کسب‌وکارهای آنلاین که دنبال راهکار ساده و واقعی هستند.

        دسته محتوا: {topic_item['pillar']}
        موضوع امروز: {topic_item['topic']}
        {feedback}

        قوانین الزامی:
        - لحن حرفه‌ای، ساده، روان و کاملاً دیجیتال مارکتینگی (بدون تشبیه به مغازه/سوپرمارکت و بدون اصطلاحات فنی سنگین).
        - بدون داستان خیالی، بدون اغراق و بدون کلمات عاشقانه.
        - کپشن بین ۶۵ تا ۱۱۰ کلمه با پاراگراف‌های کوتاه و حداکثر ۲ تا ۳ ایموجی ساده. بدون HTML و بدون ستاره (**).

        خروجی فقط در قالب JSON:
        {{
          "card_headline": "تیتر کوتاه و واضح برای روی کارت گرافیکی (حداکثر ۹ کلمه)",
          "card_key_point": "نکته کلیدی یا مثال کوتاه برای باکس داخل کارت (۱۵ تا ۲۵ کلمه)",
          "caption": "متن کامل کپشن تلگرام و بله"
        }}
        """
        data = call_gemini_json(prompt)
        if not data or not all(data.get(k) for k in ["card_headline", "card_key_point", "caption"]):
            return None

        approved, reason = review_content(data["caption"], data["card_headline"], kind="edu")
        if approved:
            print(f"✅ پست آموزشی در داوری تایید شد: {reason}")
            return data
        print(f"⚠ پیش‌نویس آموزشی (تلاش {attempt + 1}) رد شد: {reason}")
        feedback = f"اصلاح الزامی نسبت به نسخه قبلی: {reason}"

    print("ℹ پست آموزشی پس از بازنویسی هم تایید نشد؛ منتشر نمی‌شود.")
    return None


def strip_html(text):
    clean = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", clean).strip()


def extract_rss_image(item):
    enclosure = item.find("enclosure")
    if enclosure is not None and enclosure.get("url"):
        return enclosure.get("url")
    for elem in item.iter():
        if elem.tag.endswith("}content") or elem.tag.endswith("}thumbnail") or elem.tag == "media:content":
            url = elem.get("url")
            if url and any(ext in url.lower() for ext in [".jpg", ".jpeg", ".png", ".webp"]):
                return url
    for tag in ["description", "{http://purl.org/rss/1.0/modules/content/}encoded"]:
        node = item.find(tag)
        if node is not None and node.text:
            match = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', node.text)
            if match:
                return match.group(1)
    return None


def download_image_bytes(url):
    try:
        res = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=20)
        if res.status_code == 200 and len(res.content) > 5000:
            return res.content
    except Exception as e:
        print(f"⚠ خطا در دانلود تصویر خبر: {e}")
    return None


def generate_news_with_gate(state):
    feeds = [
        {"name": "زومیت", "url": "https://www.zoomit.ir/feed/"},
        {"name": "دیجیاتو", "url": "https://digiato.com/topic/tech/feed/"},
    ]
    sent_links = set(state.get("sent_news_links", []))
    candidates = []

    for feed in feeds:
        try:
            res = requests.get(feed["url"], headers={"User-Agent": USER_AGENT}, timeout=15)
            root = ET.fromstring(res.content)
            for item in root.findall(".//item")[:10]:
                t_node, l_node = item.find("title"), item.find("link")
                if t_node is None or l_node is None or not t_node.text or not l_node.text:
                    continue
                link = l_node.text.strip()
                if link in sent_links:
                    continue
                img_url = extract_rss_image(item)
                if not img_url:
                    continue
                d_node = item.find("description")
                summary = strip_html(d_node.text if d_node is not None else "")[:350]
                candidates.append({
                    "source": feed["name"],
                    "title": t_node.text.strip(),
                    "summary": summary,
                    "link": link,
                    "image_url": img_url,
                })
        except Exception as e:
            print(f"⚠ خطا در دریافت فید {feed['name']}: {e}")

    if not candidates:
        print("ℹ خبر جدید و دارای تصویر یافت نشد.")
        return None

    list_text = "\n".join(
        [f"{i}. [{c['source']}] {c['title']} | خلاصه: {c['summary']}" for i, c in enumerate(candidates)]
    )

    prompt = f"""
    تو سردبیر تحلیلی کانال دیجیتال مارکتینگ 'شتاب‌افزا' هستی.
    از بین اخبار زیر، فقط خبری را انتخاب کن که مستقیم به «کسب‌وکار آنلاین، شبکه‌های اجتماعی، هوش مصنوعی کاربردی، تبلیغات یا ابزارهای دیجیتال» ربط داشته باشد.
    اخبار خودرو، سیاست، حوادث و گیم را مطلقاً انتخاب نکن.
    اگر هیچ خبری امتیاز ارتباط ۷ از ۱۰ یا بالاتر ندارد، selected_index را -1 بگذار.

    اخبار:
    {list_text}

    خروجی فقط JSON:
    {{
      "selected_index": 0,
      "relevance_score": 8,
      "card_headline": "تیتر کوتاه و گویای فارسی برای روی عکس (حداکثر ۱۰ کلمه)",
      "caption": "۳ تا ۴ خط شامل: ۱) چه اتفاقی افتاد (واقعی و مستند بر اساس خلاصه) ۲) این خبر چه معنی برای پیج‌ها و فروش آنلاین دارد. بدون لینک خروج و بدون اغراق."
    }}
    """
    result = call_gemini_json(prompt)
    if not result:
        return None

    idx = result.get("selected_index")
    score = result.get("relevance_score", 0)
    if idx is None or int(idx) < 0 or int(score) < 7 or int(idx) >= len(candidates):
        print("ℹ خبر با امتیاز ارتباط بالا وجود نداشت؛ امروز خبر منتشر نمی‌شود.")
        return None

    chosen = candidates[int(idx)]
    card_headline = result.get("card_headline", "").strip()
    caption = result.get("caption", "").strip()
    if not card_headline or not caption:
        return None

    approved, reason = review_content(caption, card_headline, kind="news")
    if not approved:
        print(f"ℹ خبر در داوری کیفی رد شد: {reason}")
        return None

    img_bytes = download_image_bytes(chosen["image_url"])
    if not img_bytes:
        print("ℹ دانلود عکس اصلی خبر ناموفق بود؛ منتشر نمی‌شود.")
        return None

    return {
        "source": chosen["source"],
        "link": chosen["link"],
        "card_headline": card_headline,
        "caption": f"{caption}\n\n📌 منبع: {chosen['source']}",
        "bg_bytes": img_bytes,
    }


def upload_photo(api_url, chat_id, caption, png_bytes, channel_label):
    safe_caption = caption[:980].rstrip() + f"\n\n🆔 {chat_id}"
    try:
        res = requests.post(
            api_url,
            data={"chat_id": chat_id, "caption": safe_caption},
            files={"photo": ("shetabafza_card.png", png_bytes, "image/png")},
            timeout=30,
        )
        if res.status_code == 200:
            print(f"✅ ارسال به {channel_label} موفق بود.")
            return True
        print(f"❌ خطا در ارسال به {channel_label} ({res.status_code}): {res.text}")
    except Exception as e:
        print(f"❌ استثنا در ارسال به {channel_label}: {e}")
    return False


def publish_to_channels(caption, png_bytes):
    tg_ok = upload_photo(
        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto",
        TELEGRAM_CHANNEL_ID,
        caption,
        png_bytes,
        "تلگرام",
    )
    bale_ok = upload_photo(
        f"https://tapi.bale.ai/bot{BALE_BOT_TOKEN}/sendPhoto",
        BALE_CHANNEL_ID,
        caption,
        png_bytes,
        "بله",
    )
    return tg_ok or bale_ok


if __name__ == "__main__":
    check_env()
    mode = sys.argv[1] if len(sys.argv) > 1 else "edu"
    state = load_state()
    state_changed = False

    print(f"=== اجرای موتور تمام‌خودکار شتاب‌افزا | حالت: {mode} ===")

    if mode in ["edu", "both"]:
        topic_item = pick_next_topic(state)
        edu_data = generate_edu_with_gate(topic_item)
        if edu_data:
            png = build_edu_card(topic_item["pillar"], edu_data["card_headline"], edu_data["card_key_point"])
            if publish_to_channels(edu_data["caption"], png):
                state["used_topic_ids"].append(topic_item["id"])
                state_changed = True

    if mode in ["news", "both"]:
        news_data = generate_news_with_gate(state)
        if news_data:
            png = build_news_card(news_data["source"], news_data["card_headline"], news_data["bg_bytes"])
            if publish_to_channels(news_data["caption"], png):
                state["sent_news_links"].append(news_data["link"])
                state_changed = True

    if state_changed:
        save_state(state)
        print("✅ وضعیت جدید در state.json ذخیره شد.")
    else:
        print("ℹ در این اجرا هیچ پستی منتشر نشد (یا خبری مناسب نبود یا از فیلتر کیفی رد نشد).")
