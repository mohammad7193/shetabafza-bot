from google import genai
from google.genai import types
import requests
import random
import os
import sys
import time
import json
import re
import xml.etree.ElementTree as ET

# ================= تنظیمات امنیتی و کانال‌ها =================
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
BALE_BOT_TOKEN = os.environ.get("BALE_BOT_TOKEN")

TELEGRAM_CHANNEL_ID = "@shetabafza"
BALE_CHANNEL_ID = "@shetabafza_ir"

EDU_HISTORY_FILE = "history.txt"
NEWS_HISTORY_FILE = "news_history.txt"
# ============================================================


def read_recent_history(filepath, limit=30):
    if not os.path.exists(filepath):
        return []
    with open(filepath, "r", encoding="utf-8") as file:
        lines = [line.strip() for line in file if line.strip()]
    return lines[-limit:]


def append_history(filepath, entry, max_keep=150):
    lines = read_recent_history(filepath, limit=max_keep)
    lines.append(entry.strip())
    with open(filepath, "w", encoding="utf-8") as file:
        file.write("\n".join(lines[-max_keep:]) + "\n")


def generate_edu_post(max_retries=3):
    client = genai.Client(api_key=GEMINI_API_KEY)
    past_topics = "\n".join(read_recent_history(EDU_HISTORY_FILE, limit=30)) or "تاریخچه‌ای وجود ندارد."

    prompt = f"""
    تو یک استراتژیست دیجیتال مارکتینگ در کانال 'شتاب‌افزا' هستی.
    مخاطب تو: ادمین‌ها، صاحبان پیج‌های اینستاگرامی، کانال‌های فروشگاهی و کسب‌وکارهای آنلاین هستند که نیاز به راهکار عملی دارند اما دانش فنی پیچیده ندارند.

    موضوعات تکراری اخیر که نباید تکرار شوند:
    {past_topics}

    یک پست آموزشی درباره دیجیتال مارکتینگ یا افزایش فروش آنلاین بنویس.
    قوانین الزامی:
    1. فضا کاملاً دیجیتال و آنلاین باشد (درباره پیج، کانال، محتوا، اعتمادسازی آنلاین و مشتری اینترنتی) اما با زبانی بسیار ساده و روان.
    2. از اصطلاحات فنی سنگین (مثل سئو تکنیکال، هاست، سرور، کراولر، اسکیما) استفاده نکن.
    3. یک تکنیک خرد و عملی بده که مخاطب همین امروز در پیج یا کانالش اجرا کند.
    4. هیچ داستان خیالی، اغراق یا روایت ساختگی ننویس. استفاده از کلمات عاشقانه مطلقاً ممنوع است.

    خروجی را دقیقاً در قالب JSON زیر برگردان:
    {{
        "caption": "متن کامل پست با پاراگراف‌های کوتاه و ایموجی مناسب، بدون تگ HTML و بدون ستاره، بین ۷۰ تا ۱۰۰ کلمه",
        "image_keyword": "۱ تا ۳ کلمه انگلیسی از ملموس‌ترین شیء فیزیکی مرتبط با متن بدون هیچ انسان یا چهره‌ای (مثلاً: smartphone desk)",
        "history_topic": "خلاصه موضوع در ۳ تا ۴ کلمه فارسی برای ثبت در تاریخچه"
    }}
    """

    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model="gemini-3.6-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json"
                ),
            )
            data = json.loads(response.text)
            if data.get("caption") and data.get("image_keyword") and data.get("history_topic"):
                return data["caption"].strip(), data["image_keyword"].strip(), data["history_topic"].strip()
        except Exception as e:
            print(f"⚠ تلاش {attempt + 1} برای تولید پست آموزشی ناموفق بود: {e}")
            time.sleep(15)

    print("❌ تولید پست آموزشی متوقف شد (خطای سرور هوش مصنوعی).")
    return None, None, None


def get_pexels_image(image_keyword):
    headers = {"Authorization": PEXELS_API_KEY}
    search_url = f"https://api.pexels.com/v1/search?query={image_keyword}&per_page=15"
    try:
        response = requests.get(search_url, headers=headers, timeout=15).json()
        if response.get("photos"):
            return random.choice(response["photos"])["src"]["large"]
    except Exception as e:
        print(f"⚠ خطا در دریافت تصویر از Pexels: {e}")
    return "https://images.pexels.com/photos/3184418/pexels-photo-3184418.jpeg"


def extract_rss_image(item):
    # 1. بررسی تگ enclosure
    enclosure = item.find("enclosure")
    if enclosure is not None and enclosure.get("url"):
        return enclosure.get("url")

    # 2. بررسی تگ‌های media:content یا media:thumbnail
    for elem in item.iter():
        if elem.tag.endswith("content") or elem.tag.endswith("thumbnail"):
            url = elem.get("url")
            if url and any(ext in url.lower() for ext in [".jpg", ".jpeg", ".png", ".webp"]):
                return url

    # 3. بررسی متن داخل description یا content:encoded
    for tag_name in ["description", "{http://purl.org/rss/1.0/modules/content/}encoded"]:
        node = item.find(tag_name)
        if node is not None and node.text:
            match = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', node.text)
            if match:
                return match.group(1)

    return None


def fetch_and_analyze_news(max_retries=3):
    print("در حال بررسی فیدهای خبری زومیت و دیجیاتو...")
    feeds = [
        {"name": "زومیت", "url": "https://www.zoomit.ir/feed/"},
        {"name": "دیجیاتو", "url": "https://digiato.com/topic/tech/feed/"},
    ]
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    }

    sent_links = set(read_recent_history(NEWS_HISTORY_FILE, limit=150))
    candidates = []

    for feed in feeds:
        try:
            response = requests.get(feed["url"], headers=headers, timeout=15)
            root = ET.fromstring(response.content)
            for item in root.findall(".//item")[:12]:
                title_node = item.find("title")
                link_node = item.find("link")
                if title_node is None or link_node is None:
                    continue

                title = title_node.text.strip()
                link = link_node.text.strip()
                if link in sent_links:
                    continue

                image_url = extract_rss_image(item)
                if image_url:
                    candidates.append({
                        "source": feed["name"],
                        "title": title,
                        "link": link,
                        "image": image_url,
                    })
        except Exception as e:
            print(f"⚠ خطا در خواندن فید {feed['name']}: {e}")

    if not candidates:
        print("ℹ خبر جدید و دارای تصویر یافت نشد.")
        return None, None, None

    client = genai.Client(api_key=GEMINI_API_KEY)
    titles_list = "\n".join([f"{i}. [{c['source']}] {c['title']}" for i, c in enumerate(candidates)])

    prompt = f"""
    تو سردبیر تحلیلی کانال دیجیتال مارکتینگ 'شتاب‌افزا' هستی.
    از بین تیترهای زیر، خبری را انتخاب کن که بیشترین ارتباط را با «کسب‌وکارهای اینترنتی، شبکه‌های اجتماعی، هوش مصنوعی کاربردی، یا ابزارهای دیجیتال» داشته باشد.
    اخبار بی‌ربط (مثل خودرو، واردات ماشین، سیاست، حوادث یا بازی‌های ویدیویی) را مطلقاً انتخاب نکن.

    اگر هیچ خبر مرتبطی در لیست وجود نداشت، مقدار selected_index را -1 بگذار.

    تیترها:
    {titles_list}

    خروجی را دقیقاً در قالب JSON زیر برگردان:
    {{
        "selected_index": 0,
        "analysis_caption": "متن ۳ تا ۴ خطی شامل: ۱) اصل خبر در یک جمله ساده ۲) تحلیل کوتاه اینکه این تغییر چه تاثیری روی کسب‌وکارهای آنلاین و پیج‌ها دارد. بدون لینک، بدون اغراق و بدون کلمات عاشقانه."
    }}
    """

    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model="gemini-3.6-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json"
                ),
            )
            result = json.loads(response.text)
            idx = int(result.get("selected_index", -1))
            caption = result.get("analysis_caption", "").strip()

            if idx == -1:
                print("ℹ امروز خبر مرتبطی با حوزه دیجیتال مارکتینگ منتشر نشده بود.")
                return None, None, None

            if 0 <= idx < len(candidates) and caption:
                chosen = candidates[idx]
                final_caption = f"{caption}\n\n📌 منبع: {chosen['source']}"
                return final_caption, chosen["image"], chosen["link"]
        except Exception as e:
            print(f"⚠ تلاش {attempt + 1} برای تحلیل خبر ناموفق بود: {e}")
            time.sleep(15)

    print("❌ تحلیل خبر به دلیل خطای سرور انجام نشد (از انتشار خبر خام جلوگیری شد).")
    return None, None, None


def send_photo_to_channels(caption, image_url):
    # محدودیت کاراکتر کپشن در تلگرام و بله ۱۰۲۴ کاراکتر است
    tg_text = f"{caption}\n\n🆔 {TELEGRAM_CHANNEL_ID}"[:1020]
    bale_text = f"{caption}\n\n🆔 {BALE_CHANNEL_ID}"[:1020]

    res_tg = requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto",
        data={"chat_id": TELEGRAM_CHANNEL_ID, "photo": image_url, "caption": tg_text},
        timeout=20,
    )
    if res_tg.status_code == 200:
        print("✅ پست با موفقیت در تلگرام منتشر شد.")
    else:
        print(f"❌ خطای ارسال به تلگرام ({res_tg.status_code}): {res_tg.text}")

    res_bale = requests.post(
        f"https://tapi.bale.ai/bot{BALE_BOT_TOKEN}/sendPhoto",
        data={"chat_id": BALE_CHANNEL_ID, "photo": image_url, "caption": bale_text},
        timeout=20,
    )
    if res_bale.status_code == 200:
        print("✅ پست با موفقیت در بله منتشر شد.")
    else:
        print(f"❌ خطای ارسال به بله ({res_bale.status_code}): {res_bale.text}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "both"
    print(f"=== اجرای ربات شتاب‌افزا در حالت: {mode} ===")

    if mode in ["edu", "both"]:
        edu_caption, img_keyword, history_topic = generate_edu_post()
        if edu_caption and img_keyword and history_topic:
            edu_image = get_pexels_image(img_keyword)
            send_photo_to_channels(edu_caption, edu_image)
            append_history(EDU_HISTORY_FILE, f"- {history_topic}")
            print(f"✅ موضوع '{history_topic}' در تاریخچه آموزشی ثبت شد.")

    if mode in ["news", "both"]:
        news_caption, news_image, news_link = fetch_and_analyze_news()
        if news_caption and news_image and news_link:
            send_photo_to_channels(news_caption, news_image)
            append_history(NEWS_HISTORY_FILE, news_link)
            print("✅ خبر تحلیلی منتشر و در تاریخچه ثبت شد.")

    print("🎉 عملیات به پایان رسید.")
