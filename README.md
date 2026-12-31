# BONK Golf review feed

Live feed of verified 5-star Judge.me reviews for BONK Golf emails.

- `build_feed.py` reads the public reviews on bonkgolf.com (via Judge.me), keeps verified 5-star hat reviews that read well in an email, and writes `reviews.json`.
- A GitHub Action runs it every 6 hours (and on demand from the Actions tab).
- Klaviyo reads `reviews.json` as a web feed named `bonk_reviews`. Each email uses its own group so no one sees the same quote twice: `cart` (3), `browse` (3), `welcome` (3), `post` (1). `all` holds up to 30 for other uses.
- If too few reviews pass the filters, the job fails and the previous feed stays in place. The emails also keep built-in backup reviews if the feed can't be read.

Feed URL: https://raw.githubusercontent.com/bonkgolf-dev/bonk-reviews-feed/main/reviews.json
