import requests
import os
import random
import base64
import logging
import smtplib
from email.message import EmailMessage
from ics import Calendar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from jinja2 import Template
from playwright.sync_api import sync_playwright

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

OUTPUT_FILE = "weekly_events.png"

# ============================================================
# 1. Fetch calendar
# ============================================================
url = "https://calendar.google.com/calendar/ical/iare.nu_pre97odp8btuq3u2a9i6u3fnbc@group.calendar.google.com/public/basic.ics"

response = requests.get(url)
response.raise_for_status()

c = Calendar(response.text)

# ============================================================
# 2. Calculate the target week's Monday–Sunday
# ============================================================
# WEEK_DATE (YYYY-MM-DD) picks the week containing that date. By default we use
# the week containing tomorrow (Swedish time), so the Sunday evening run covers
# the upcoming week and a manual run Mon–Sat covers the current week.
stockholm_tz = ZoneInfo("Europe/Stockholm")
week_date = os.environ.get("WEEK_DATE", "").strip()
if week_date:
    target = datetime.strptime(week_date, "%Y-%m-%d")
else:
    target = datetime.now(stockholm_tz).replace(tzinfo=None) + timedelta(days=1)
monday = target - timedelta(days=target.weekday())
sunday = monday + timedelta(days=6)
monday = monday.replace(hour=0, minute=0, second=0, microsecond=0)
sunday = sunday.replace(hour=23, minute=59, second=59, microsecond=999999)

monday = monday.replace(tzinfo=stockholm_tz)
sunday = sunday.replace(tzinfo=stockholm_tz)

# ============================================================
# 3. Filter and organize events by day
# ============================================================
this_week_events = [e for e in c.events if monday <= e.begin.datetime <= sunday]

events_by_day = {
    "monday": [],
    "tuesday": [],
    "wednesday": [],
    "thursday": [],
    "friday": [],
    "saturday": [],
    "sunday": [],
}

weekday_map = {
    0: "monday",
    1: "tuesday",
    2: "wednesday",
    3: "thursday",
    4: "friday",
    5: "saturday",
    6: "sunday",
}

for event in this_week_events:
    # The calendar feed is in UTC; show local Swedish time
    start = event.begin.datetime.astimezone(stockholm_tz)
    end = event.end.datetime.astimezone(stockholm_tz)
    weekday = start.weekday()
    if weekday in weekday_map:
        events_by_day[weekday_map[weekday]].append(
            {
                "name": event.name,
                "start_time": start.strftime("%H:%M"),
                "end_time": end.strftime("%H:%M"),
            }
        )

for day in events_by_day:
    events_by_day[day].sort(key=lambda x: x["start_time"])

print(f"Found {len(this_week_events)} events this week (Monday to Sunday)\n")

# ============================================================
# 4. Load background image
# ============================================================
imgs_dir = "imgs"
background_image = None
if os.path.exists(imgs_dir):
    images = [
        f for f in os.listdir(imgs_dir) if f.lower().endswith((".png", ".jpg", ".jpeg"))
    ]
    if images:
        selected_image = random.choice(images)
        with open(os.path.join(imgs_dir, selected_image), "rb") as img_file:
            b64_string = base64.b64encode(img_file.read()).decode("utf-8")
            ext = os.path.splitext(selected_image)[1].lower().replace(".", "")
            if ext == "jpg":
                ext = "jpeg"
            background_image = f"data:image/{ext};base64,{b64_string}"
            print(f"Using background image: {selected_image}")

# ============================================================
# 5. Render HTML template
# ============================================================
with open("template.html", "r", encoding="utf-8") as f:
    template_content = f.read()

template = Template(template_content)
html_output = template.render(events=events_by_day, background_image=background_image)

# ============================================================
# 6. Generate PNG with Playwright
# ============================================================
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(
        viewport={"width": 1080, "height": 1920}, device_scale_factor=2
    )
    page.set_content(html_output)
    page.screenshot(path=OUTPUT_FILE, full_page=False)
    browser.close()

print("PNG generated: " + OUTPUT_FILE)

# ============================================================
# 7. Email the image to whoever posts the story
# ============================================================
def send_email(image_path):
    if os.environ.get("SKIP_EMAIL"):
        logger.info("SKIP_EMAIL is set, not sending email")
        return

    smtp_user = os.environ["SMTP_USER"]
    smtp_password = os.environ["SMTP_PASSWORD"]
    smtp_host = os.environ.get("SMTP_HOST") or "smtp.gmail.com"
    smtp_port = int(os.environ.get("SMTP_PORT") or 465)
    recipients = [r.strip() for r in os.environ["MAIL_TO"].split(",") if r.strip()]

    week = monday.isocalendar().week
    msg = EmailMessage()
    msg["Subject"] = f"Veckan på I – vecka {week}"
    msg["From"] = smtp_user
    msg["To"] = ", ".join(recipients)
    msg.set_content(
        f"Hej!\n\n"
        f"Här är veckans story för vecka {week} "
        f"({monday:%d/%m} – {sunday:%d/%m}), {len(this_week_events)} event i kalendern.\n\n"
        f"Lägg upp den som story och lägg till den i highlighten \"Veckan på I\".\n\n"
        f"/Automatiskt utskick"
    )

    with open(image_path, "rb") as f:
        msg.add_attachment(
            f.read(),
            maintype="image",
            subtype="png",
            filename=f"veckan_pa_i_v{week}.png",
        )

    with smtplib.SMTP_SSL(smtp_host, smtp_port) as server:
        server.login(smtp_user, smtp_password)
        server.send_message(msg)

    logger.info(f"✅ Email sent to {', '.join(recipients)}")


send_email(OUTPUT_FILE)
