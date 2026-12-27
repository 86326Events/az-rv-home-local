#!/usr/bin/env python3
"""Refreshes data/news.json for AZ RV & Mobile Home Local.

Runs in GitHub Actions. Headlines link to their publisher; no article text is copied.
A source that fails keeps its earlier items, and the problem is noted in data/status.json.
"""
import datetime as dt, email.utils, html, json, re
import xml.etree.ElementTree as ET
from pathlib import Path
import requests

DATA = Path(__file__).resolve().parent / "data"
AZ = dt.timezone(dt.timedelta(hours=-7))
NOW = dt.datetime.now(AZ)
TODAY = NOW.date()
KEEP_DAYS, MAX_NEWS, PER_SOURCE = 60, 14, 4
S = requests.Session()
S.headers["User-Agent"] = "AZRVHomeLocal/1.0 (+https://86326events.github.io/az-rv-home-local/)"

# name, kind, address, must the headline mention veterans?
NEWS = [
    ("RV Travel", "rss", "https://www.rvtravel.com/feed/", True),
    ("RV Miles", "rss", "https://rvmiles.com/feed/", True),
    ("RVBusiness", "rss", "https://rvbusiness.com/feed/", True),
    ("Escapees", "rss", "https://www.escapees.com/feed/", True),
    ("Campendium", "rss", "https://www.campendium.com/blog/feed/", True),
    ("Signals AZ", "rss", "https://www.signalsaz.com/feed/", True),
    ("KNAU", "rss", "https://www.knau.org/knau-and-arizona-news.rss", True),
    ("Cronkite News", "rss", "https://cronkitenews.azpbs.org/feed/", True),
]
# what the headline has to mention
TOPIC = re.compile(r"\bRVs?\b|\bRVers?\b|\bRVing\b|motorhome|travel trailer|fifth.wheel|camper|campground|camping|boondock|mobile home|manufactured h|park model|snowbird|quartzsite|\bBLM\b|van ?life", re.I)
SKIP = re.compile(r"arrest|murder|homicide|shooting|charged|indict|assault|sentenced|obituar|killed|dies\b|dead\b|candidate|election|endorse|sponsored|giveaway|coupon|\bdeals?\b|best .* (on amazon|to buy)|stock|quarterly|earnings|dealership|appoints|names new", re.I)
status = {}


def load(name, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except Exception:
        return default


def get(url):
    r = S.get(url, timeout=30)
    r.raise_for_status()
    return r


def clean(t, n=170):
    t = re.sub(r"\s+", " ", html.unescape(html.unescape(re.sub(r"<[^>]+>", " ", t or "")))).strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def from_rss(raw):
    root = ET.fromstring(raw[raw.find(b"<"):])
    for it in root.iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        f = {}
        for c in it:
            f.setdefault(c.tag.split("}")[-1], c)
        link = ((f["link"].text or "").strip() or f["link"].get("href", "")) if "link" in f else ""
        when = next((f[k].text for k in ("pubDate", "published", "updated", "date") if k in f and f[k].text), "")
        try:
            d = email.utils.parsedate_to_datetime(when).astimezone(AZ).date()
        except Exception:
            try:
                d = dt.date.fromisoformat(when.strip()[:10])
            except Exception:
                d = None
        yield clean(f["title"].text if "title" in f else ""), link, d


def news():
    old = load("news.json", {}).get("items", [])
    first_seen = {x["url"]: x["date"] for x in old}
    out = []
    for name, kind, url, strict in NEWS:
        try:
            r = get(url)
            rows = list({"rss": lambda: from_rss(r.content)}[kind]())
            got = []
            for title, link, d in rows:
                if not title or not re.match(r"https?://", link) or SKIP.search(title):
                    continue
                if strict and not TOPIC.search(title):
                    continue
                date = d.isoformat() if d else first_seen.get(link, TODAY.isoformat())
                if date > TODAY.isoformat():
                    date = TODAY.isoformat()
                got.append({"title": title, "url": link, "source": name, "date": date})
            got.sort(key=lambda x: x["date"], reverse=True)
            status[f"News: {name} ({url.split(chr(47),3)[-1][:40]})"] = f"ok, {len(rows)} read, {len(got)} matched"
            # keep earlier matches that have rolled off a short feed
            have = {g["url"] for g in got}
            got += [x for x in old if x["source"] == name and x["url"] not in have]
        except Exception as e:
            status[f"News: {name} ({url.split(chr(47),3)[-1][:40]})"] = "failed: " + str(e)[:140]
            got = [x for x in old if x["source"] == name]
        cut = (TODAY - dt.timedelta(days=KEEP_DAYS)).isoformat()
        got = sorted((g for g in got if g["date"] >= cut), key=lambda x: x["date"], reverse=True)
        out += got[:PER_SOURCE]
    uniq, titles = [], set()
    for x in sorted(out, key=lambda x: x["date"], reverse=True):
        key = re.sub(r"\W+", "", x["title"].lower())[:60]
        if key not in titles:
            titles.add(key)
            uniq.append(x)
    return uniq[:MAX_NEWS]


def save(name, obj):
    DATA.mkdir(exist_ok=True)
    (DATA / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    stamp = NOW.isoformat(timespec="minutes")
    n = news()
    save("news.json", {"updated": stamp, "items": n})
    save("status.json", {"updated": stamp, "sources": status})
    print(json.dumps(status, indent=1))
    print(json.dumps(n, indent=1, ensure_ascii=False))
