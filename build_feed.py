"""Build reviews.json for BONK Golf emails from live Judge.me reviews.

Pulls every public review from Judge.me, keeps verified 5-star hat reviews
that read well in an email, and splits them into groups so each email shows
different reviews. Runs on a schedule in GitHub Actions; standard library only.
"""
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser

SHOP = "9f63c4-2.myshopify.com"
URL = ("https://judge.me/reviews/all_reviews_js_based?page={page}&per_page=50"
       "&review_type=all-reviews&shop_domain=" + SHOP + "&platform=shopify")

# Products that aren't hats (reviews about these don't fit the hat emails).
NOT_HAT = re.compile(r"divot|ball marker|\btool\b|gift card|bucks|towel|polo|hoodie|shirt|"
                     r"pullover|sock|glove|bag|tempo", re.I)
# Five-star reviews that still carry a complaint or a sizing caveat.
CAVEAT = re.compile(r"\bbut\b|\bwish|however|too (small|big|tight|loose)|slightly|a bit|"
                    r"\bsmall\b|\bbig\b|\bloose\b|\btight\b|sits high|return|exchang|wrong|"
                    r"issue|problem|disappoint|never got|haven.t|hasn.t|late|delay|damag", re.I)
# Reviews about the hat in use earn a higher score.
GOOD = re.compile(r"tee|marker|magnet|comfort|fit|quality|compliment|course|round|golf|"
                  r"durab|breathab|waterproof|favorite|best hat|go to hat|every color", re.I)
# Reviews written about someone else's hat (gifts) read weaker than a golfer's own words.
THIRD_PARTY = re.compile(r"husband|wife|\bsons?\b|daughter|\bdad\b|father|boyfriend|girlfriend|brother|"
                         r"\bBIL\b|in-law|\bgift|christmas|birthday|receiver|he loves|he likes|she loves", re.I)
PROFANE = re.compile(r"\b(shit|fuck|damn|hell|ass|crap)\b", re.I)

MIN_LEN, MAX_LEN = 60, 210


class RevParser(HTMLParser):
    """Turns Judge.me's widget HTML into a list of review dicts."""

    def __init__(self):
        super().__init__()
        self.reviews, self.cur, self.field, self.depth = [], None, None, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "div" and "jdgm-rev" in cls:
            self.cur = {"id": a.get("data-review-id", ""),
                        "verified": a.get("data-verified-buyer") == "true",
                        "stars": 0, "author": "", "date": "", "product": "",
                        "body": "", "pics": 0}
            self.reviews.append(self.cur)
            return
        if self.cur is None:
            return
        if "jdgm-rev__rating" in cls:
            self.cur["stars"] = int(float(a.get("data-score") or 0))
        elif "jdgm-rev__timestamp" in cls:
            self.cur["date"] = (a.get("data-content") or "")[:10]
        elif "jdgm-rev__author" in cls:
            self.field = "author"
        elif "jdgm-rev__prod-link" in cls:
            self.field = "product"
        elif "jdgm-rev__body" in cls:
            self.field, self.depth = "body", 1
            return
        elif tag == "img" and self.field is None and "jdgm-rev__pic-img" in cls:
            self.cur["pics"] += 1
        if self.field == "body" and tag == "div":
            self.depth += 1
        if self.field == "body" and tag in ("p", "br"):
            self.cur["body"] += " "

    def handle_endtag(self, tag):
        if self.field in ("author", "product") and tag in ("span", "a"):
            self.field = None
        elif self.field == "body" and tag == "div":
            self.depth -= 1
            if self.depth <= 0:
                self.field = None

    def handle_data(self, data):
        if self.cur is not None and self.field:
            self.cur[self.field] += data


def fetch_all():
    out = []
    for page in range(1, 60):
        req = urllib.request.Request(URL.format(page=page),
                                     headers={"User-Agent": "bonk-reviews-feed/1.0",
                                              "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8"))
        p = RevParser()
        p.feed(data.get("html") or "")
        if not p.reviews:
            break
        out.extend(p.reviews)
        time.sleep(0.5)
    return out


def display_name(author):
    """'anthony gagliardi' -> 'Anthony G.'; one-word names stay as they are."""
    words = [w for w in re.split(r"\s+", author.strip()) if w]
    if not words or not re.match(r"^[A-Za-z]", words[0]) or words[0].lower() == "anonymous":
        return None
    first = words[0][:1].upper() + words[0][1:].lower()
    if len(words) > 1 and re.match(r"^[A-Za-z]", words[-1]):
        return f"{first} {words[-1][0].upper()}."
    return first


def tidy(text):
    t = re.sub(r"\s+", " ", unescape(text)).strip()
    t = re.sub(r"\s*[:;]-?[)(DP]", "", t)                 # emoticons like :)
    # Drop trailing sentences that start in lower case (usually a rushed sign-off).
    parts = re.split(r"(?<=[.!?])\s+", t)
    while len(parts) > 1 and parts[-1][:1].islower():
        parts.pop()
    t = " ".join(parts)
    t = re.sub(r"\s+([!?.,;:])", r"\1", t)
    t = re.sub(r"\bbonk\b", "BONK", t, flags=re.I)
    t = re.sub(r"\bball market\b", "ball marker", t, flags=re.I)   # common typo
    t = re.sub(r"!{2,}", "!", t)
    if t and t[-1] not in ".!?\"'”":
        t += "."
    return t


def build(raw):
    seen_text, seen_author, pool = set(), set(), []
    for r in raw:
        body, product = tidy(r["body"]), re.sub(r"\s+", " ", r["product"]).strip()
        name = display_name(r["author"])
        if not (r["stars"] == 5 and r["verified"] and name):
            continue
        if not (MIN_LEN <= len(body) <= MAX_LEN) or NOT_HAT.search(product):
            continue
        if CAVEAT.search(body) or PROFANE.search(body) or THIRD_PARTY.search(body):
            continue
        key = body.lower()[:80]
        if key in seen_text:          # same review posted for several products
            continue
        seen_text.add(key)
        score = len(set(m.group(0).lower() for m in GOOD.finditer(body)))
        if score < 2:
            continue
        pool.append({"name": name, "text": body, "product": product, "date": r["date"],
                     "score": score, "author_key": r["author"].strip().lower()})

    # Newest first, best-scored first within the same month.
    pool.sort(key=lambda x: (x["date"][:7], x["score"], x["date"]), reverse=True)

    picks = []
    for r in pool:
        if r["author_key"] in seen_author:
            continue
        seen_author.add(r["author_key"])
        picks.append(r)

    # Each email gets its own reviews, so nobody sees the same quote twice.
    slots = [("cart", 3), ("browse", 3), ("welcome", 3), ("post", 1)]
    groups, i = {}, 0
    for slot, n in slots:
        groups[slot] = [{k: r[k] for k in ("name", "text", "product", "date")}
                        for r in picks[i:i + n]]
        i += n
    # Website: up to 10 reviews.
    groups["site"] = [{k: r[k] for k in ("name", "text", "product", "date")} for r in picks[:10]]
    groups["photos"] = pick_photos(10)
    groups["all"] = [{k: r[k] for k in ("name", "text", "product", "date")} for r in picks[:30]]
    groups["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    groups["stats"] = {"reviews_read": len(raw),
                       "five_star_verified": sum(1 for r in raw if r["stars"] == 5 and r["verified"]),
                       "email_ready": len(picks)}
    return groups


def pick_photos(n):
    """A fresh set of lifestyle photos each day, from the Drive folder mirror."""
    import os
    import random
    if not os.path.exists("photos.json"):
        return []
    photos = json.load(open("photos.json"))["photos"]
    rnd = random.Random(datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    return [{"url": p["url"], "w": p["w"], "h": p["h"]}
            for p in rnd.sample(photos, min(n, len(photos)))]


def main():
    if len(sys.argv) > 1:              # local test: python build_feed.py sample.html
        p = RevParser()
        p.feed(open(sys.argv[1], encoding="utf-8").read())
        raw = p.reviews
    else:
        raw = fetch_all()
    feed = build(raw)
    if not feed["cart"] or not feed["browse"] or not feed["welcome"] or not feed["post"]:
        sys.exit("Not enough reviews passed the filters; keeping the previous feed.")
    with open("reviews.json", "w", encoding="utf-8") as f:
        json.dump(feed, f, ensure_ascii=False, indent=1)
    print(json.dumps(feed["stats"]))


if __name__ == "__main__":
    main()
