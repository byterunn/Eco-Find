"""Download the product image each retailer publishes for a product page.

For every catalogue record the script reads the product page it links to, takes
the page's own Open Graph image (or Twitter image), saves it under
frontend/images/<id>.<ext> and records the local path in the product JSON.

It only ever uses the image the retailer itself attaches to that product page, so
an image cannot end up on the wrong product. If a page cannot be read or has no
image, the record keeps image=null and the UI shows a labelled product-type illustration.

Usage:  python scripts/fetch_images.py [--force]
"""
from __future__ import annotations

import gzip
import html as html_lib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "backend" / "data" / "products"
OUT = ROOT / "frontend" / "images"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/126.0 Safari/537.36")

OG_PATTERNS = [
    re.compile(r'<meta[^>]+property=["\']og:image(?::secure_url)?["\'][^>]+content=["\']([^"\']+)', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', re.I),
    re.compile(r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)', re.I),
]


def fetch(url: str, binary: bool = False, timeout: int = 25):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*" if binary else "text/html,application/xhtml+xml",
        "Accept-Language": "en-IN,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout) as res:
        raw = res.read()
        if res.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        return raw, res.headers.get("Content-Type", "")


def image_url_from_html(html: str) -> str | None:
    for pattern in OG_PATTERNS:
        match = pattern.search(html)
        if match:
            url = html_lib.unescape(match.group(1).strip())
            if url.startswith("//"):
                url = "https:" + url
            if url.startswith("http://"):
                url = "https://" + url[len("http://"):]
            return url if url.startswith("https://") else None
    return None


def extension(content_type: str, url: str) -> str:
    if "png" in content_type or url.lower().split("?")[0].endswith(".png"):
        return "png"
    if "webp" in content_type:
        return "webp"
    if "gif" in content_type:
        return "gif"
    return "jpg"


def fetch_page(url: str, attempts: int = 3, delay: float = 3.0):
    """Fetch with backoff; retailers rate-limit bursts of requests."""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return fetch(url)
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code in (429, 503) and attempt < attempts - 1:
                time.sleep(delay * (attempt + 2))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
            if attempt < attempts - 1:
                time.sleep(delay)
                continue
            raise
    raise last  # pragma: no cover


def product_photo(url: str, delay: float) -> str | None:
    parts = urlsplit(url)
    if "/products/" in parts.path:
        handle = parts.path.rstrip("/").split("/products/")[-1]
        endpoint = urlunsplit((parts.scheme, parts.netloc, "/products/" + handle + ".js", "", ""))
        try:
            raw, _ = fetch(endpoint, timeout=10)
            record = json.loads(raw)
            if isinstance(record, dict) and record.get("handle") == handle:
                photo = record.get("featured_image") or ""
                if photo.startswith("//"):
                    photo = "https:" + photo
                if photo.startswith("https://"):
                    return photo
        except (OSError, ValueError):
            pass
    page, _ = fetch_page(url, delay=delay)
    return image_url_from_html(page.decode("utf-8", "ignore"))


def main() -> int:
    force = "--force" in sys.argv
    delay = 3.0
    if "--delay" in sys.argv:
        delay = float(sys.argv[sys.argv.index("--delay") + 1])
    OUT.mkdir(parents=True, exist_ok=True)
    ok = skipped = failed = 0
    for path in sorted(DATA.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        changed = False
        for product in doc["products"]:
            pid = product["id"]
            existing = OUT.glob(f"{pid}.*")
            local = next(existing, None)
            if local and not force:
                changed |= product.get("image") != f"images/{local.name}"
                product["image"] = f"images/{local.name}"
                skipped += 1
                continue
            try:
                src = product_photo(product["purchase_url"], delay)
                if not src:
                    print(f"  no image   {pid}")
                    failed += 1
                    continue
                blob, ctype = fetch_page(src, delay=delay)
                if not ctype.startswith("image/"):
                    failed += 1
                    continue
                if len(blob) < 2000:
                    print(f"  tiny image {pid}")
                    failed += 1
                    continue
                name = f"{pid}.{extension(ctype, src)}"
                (OUT / name).write_bytes(blob)
                # Only the local copy is recorded: the remote URL is not stored, so a
                # later page change can never leave the catalogue pointing at a stale CDN path.
                product["image"] = f"images/{name}"
                changed = True
                ok += 1
                print(f"  saved      {pid} ({len(blob) // 1024} KB)")
                time.sleep(delay)
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as exc:
                print(f"  failed     {pid}: {exc}")
                failed += 1
        if changed:
            path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nImages downloaded: {ok}, already present: {skipped}, unavailable: {failed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
