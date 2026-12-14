"""External sources of public data about device MODELS: EPREL and endoflife.date.

Only model names and EPREL registration numbers are sent to these services: never anything about a unit
or about the institution (no serial numbers, no user data, a generic User-Agent).

* EPREL (EU product database for energy labelling, https://eprel.ec.europa.eu). Without an API key it
  only gives a product by its registration number: /qr/<n> redirects to the product group, and
  /api/products/<group>/<n> returns the record. Listing and searching need a key. So an operator links a
  model to its registration number (from the energy label QR code or the box) and the record is then
  refreshed automatically. Contact details of people are dropped on reading.
  Coverage: smartphones and tablets placed on the EU market from June 2025 (Regulation (EU) 2023/1669).
* endoflife.date (community-maintained, MIT licence, https://endoflife.date/docs/api). One list per
  brand; each cycle has releaseDate, support and eol (end of security updates).
* ENERGY STAR (US EPA, public domain). Computers certified under specification 9.0, downloaded whole
  (CSV, about 1 MB, ~1,850 models; almost all on the market from 2023). It gives the typical energy
  consumption (TEC, kWh/year) and the limit for the model. It does not cover phones.
"""
import csv
import io
import re
import time

import requests

USER_AGENT = "DeviceHub-model-data/0.1 (+https://github.com/ereuse/devicehub-django)"
TIMEOUT = 30
PAUSE = 1.0  # seconds between requests to the same service

# legal-form and generic words dropped from manufacturer names before matching
_NOISE = {"inc", "ltd", "co", "corp", "corporation", "company", "limited", "llc", "gmbh", "bv", "b", "v", "sa", "sl",
          "ag", "plc", "electronics", "electronic", "mobile", "mobility", "technology", "technologies", "global", "oy"}
# first meaningful word of the manufacturer -> canonical brand
_BRANDS = {"hmd": "nokia", "motorola": "motorola", "lenovo": "lenovo", "samsung": "samsung", "google": "google",
           "fairphone": "fairphone", "apple": "apple", "oneplus": "oneplus", "nokia": "nokia",
           "hewlett": "hp", "hp": "hp", "dell": "dell", "honor": "honor", "xiaomi": "xiaomi"}


def _words(s):
    return [w for w in re.split(r"[^a-z0-9+]+", (s or "").lower()) if w]


def brand(manufacturer):
    words = [w for w in _words(manufacturer) if w not in _NOISE]
    return _BRANDS.get(words[0], words[0]) if words else ""


def model_key(manufacturer, model):
    """(brand, model) as stored in ModelData: 'Fairphone B.V.', ' FP5 ' -> ('fairphone', 'fp5')."""
    return brand(manufacturer), " ".join((model or "").lower().split())


class Http:
    """The two kinds of request the sources make. Tests replace it with a fake."""

    def __init__(self, pause=PAUSE):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.pause = pause

    def _request(self, url, *, headers=None, timeout=TIMEOUT, allow_redirects=True):
        r = self.session.get(url, headers=headers, timeout=timeout, allow_redirects=allow_redirects)
        time.sleep(self.pause)
        return r

    def get_json(self, url, headers=None):
        r = self._request(url, headers=headers)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def get_text(self, url):
        r = self._request(url, timeout=TIMEOUT * 4)
        r.raise_for_status()
        r.encoding = r.encoding or "utf-8"
        return r.text

    def redirect_location(self, url):
        r = self._request(url, allow_redirects=False)
        return r.headers.get("Location") if r.is_redirect else None

# ---------------------------------------------------------------------------
# EPREL

EPREL = "https://eprel.ec.europa.eu"
EPREL_DROP = {"contactDetails", "contactId", "organisation", "importedOn", "exportDateTS", "versionId",
              "generatedLabels", "uploadedLabels", "energyLabelId", "blocked", "visibleToUkMsa"}


def eprel_number(text):
    """Registration number from a number or any EPREL URL (label QR code, product page, API)."""
    text = str(text or "").strip()
    if text.isdigit():
        return text
    m = re.search(r"eprel\.ec\.europa\.eu/(?:screen/product/[a-z0-9]+/|qr/|api/products/[a-z0-9]+/)(\d+)", text)
    return m.group(1) if m else None


def eprel_record(http, number):
    """The EPREL record of a registration number without people's contact details, or None."""
    location = http.redirect_location(f"{EPREL}/qr/{number}") or ""
    m = re.search(r"/(?:screen/product|api/products)/([a-z0-9]+)/\d+", location)
    if not m:
        return None
    record = http.get_json(f"{EPREL}/api/products/{m.group(1)}/{number}")
    return {k: v for k, v in record.items() if k not in EPREL_DROP} if record else None


# ---------------------------------------------------------------------------
# endoflife.date

ENDOFLIFE = "https://endoflife.date/api"
ENDOFLIFE_PRODUCTS = {"samsung": "samsung-mobile", "google": "pixel", "fairphone": "fairphone", "apple": "iphone",
                      "motorola": "motorola-mobility", "nokia": "nokia", "oneplus": "oneplus"}


def endoflife_product(manufacturer):
    return ENDOFLIFE_PRODUCTS.get(brand(manufacturer))


def endoflife_cycle(cycles, manufacturer, model):
    """The cycle of a model in a brand's list, or None. Matches, in this order: Samsung model code in the
    manufacturer's link (SM-A125F), Fairphone FPn, and the commercial name (releaseLabel)."""
    b, code = brand(manufacturer), (model or "").strip().upper()
    if b == "samsung" and code:
        code = re.sub(r"/DS[A-Z]*$", "", code)
        for c in cycles:
            m = re.search(r"doc\.samsungmobile\.com/([A-Za-z0-9-]+)/", c.get("link") or "", re.I)
            if m and m.group(1).upper() == code:
                return c
    if b == "fairphone" and re.fullmatch(r"FP\d\+?", code):
        for c in cycles:
            if str(c.get("cycle")) == code[2:]:
                return c
    name = " ".join(_words(model))
    if name:
        for c in cycles:
            label = " ".join(_words(c.get("releaseLabel")))
            if label and label in (name, f"{b} {name}"):
                return c
    return None


def _date(v):
    return v if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) else None


def endoflife_data(product, cycle):
    """The fields kept from a cycle: dates only when they are dates (support/eol may be true/false)."""
    data = {"product": product, "cycle": str(cycle.get("cycle")), "releaseLabel": cycle.get("releaseLabel"),
            "releaseDate": _date(cycle.get("releaseDate")), "supportEnd": _date(cycle.get("support")),
            "securityEnd": _date(cycle.get("eol")), "link": cycle.get("link")}
    return {k: v for k, v in data.items() if v}


# ---------------------------------------------------------------------------
# ENERGY STAR

ENERGYSTAR_CSV = "https://data.energystar.gov/api/views/rxdj-2c88/rows.csv?accessType=DOWNLOAD"
ENERGYSTAR_PAGE = "https://www.energystar.gov/productfinder/product/certified-computers/details/{id}"
ENERGYSTAR_SPEC = "https://www.energystar.gov/products/spec/computers_specification_version_9_0_pd"
_ES_NOISE = {"energy", "star", "pc", "ai", "laptop", "notebook", "desktop", "computer", "system", "aio", "the",
             "inch", "with", "and", "series", "next", "gen"}


def _es_tokens(text, brand_name=""):
    """Tokens that identify a model: no brand, no marketing words, no screen size ('14 inch', '15.6"').
    Other numbers stay: 'Gen 6' and 'Gen 7' are different models."""
    text = re.sub(r"\b\d{1,2}(?:\.\d)?\s*(?:-?inch\b|\")", " ", text or "", flags=re.I)
    return {t for t in _words(text) if t not in _ES_NOISE and t != brand_name}


def energystar_rows(http):
    """The certified computers, reduced to what matching and the passport need."""
    rows = []
    for r in csv.DictReader(io.StringIO(http.get_text(ENERGYSTAR_CSV))):
        b = brand(r.get("Brand Name"))
        names = [r.get("Model Name", ""), r.get("Model Number", "")]
        names += [v for v in re.split(r"[;,]", r.get("Additional Model Information") or "") if v.strip()]
        rows.append({"id": (r.get("ENERGY STAR Unique ID") or "").strip(), "brand": b,
                     "names": [t for t in (_es_tokens(n, b) for n in names) if t],
                     "words": set(_words(" ".join(names))), "row": r})
    return rows


def _us_date(v):
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", (v or "").strip())
    return f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else None


def _number(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def energystar_match(rows, manufacturer, model):
    """The ENERGY STAR row of a model, or None when there is none or more than one could be it.

    Strict on purpose: a wrong match would put another model's declaration in a passport. A row matches
    when the model's tokens are all in one of its names with at most one more (HP adds sizes and words),
    or, for Lenovo, when its machine type (first 4 characters of '20L5S0E700') is listed."""
    b = brand(manufacturer)
    core = _es_tokens(model, b)
    mt = next((w[:4] for w in _words(model) if b == "lenovo" and re.fullmatch(r"\d{2}[0-9a-z]{2}[0-9a-z]{4,}", w)), None)
    found = {}
    for r in rows:
        if r["brand"] != b:
            continue
        if mt and mt in r["words"]:
            found[r["id"]] = r
        elif core and any(core <= n and len(n - core) <= 1 for n in r["names"]):
            found[r["id"]] = r
    return next(iter(found.values())) if len(found) == 1 else None


def energystar_data(match):
    r = match["row"]
    data = {"id": match["id"], "brand": r.get("Brand Name"), "modelName": (r.get("Model Name") or "").strip(),
            "modelNumber": (r.get("Model Number") or "").strip(), "type": r.get("Type"),
            "tecKwh": _number(r.get("TEC of Model (kWh)")),
            "tecMaxKwh": _number(next((v for k, v in r.items() if k and k.startswith("Maximum TEC")), None)),
            "marketDate": _us_date(r.get("Date Available On Market")), "certifiedDate": _us_date(r.get("Date Certified")),
            "markets": r.get("Markets"), "url": ENERGYSTAR_PAGE.format(id=match["id"])}
    return {k: v for k, v in data.items() if v not in (None, "")}
