"""Turn a messy vendor row into clean inputs for matching: name, domain, city.

Nothing here knows about any specific company; it only handles generic patterns
(legal suffixes, free-mail domains, city spellings, finance-system noise).
"""
import re

FREE_MAIL = {"gmail", "googlemail", "yahoo", "ymail", "outlook", "hotmail", "live", "msn",
             "icloud", "rediffmail", "protonmail", "aol"}

# Legal-entity words dropped from the END of a name (repeatedly): "x technologies pvt ltd" -> "x technologies"
LEGAL_SUFFIX = {"pvt", "private", "ltd", "limited", "llp", "llc", "inc", "corp", "corporation", "co", "plc", "opc"}

# Finance-system noise at the START of a name: "Accounts Dept - X" -> "X"
NOISE_PREFIX = re.compile(r"^(accounts?\s+(dept|department)|a/?p|payments?|vendor)\s*[-:]\s*", re.I)

CITY_ALIASES = {"bangalore": "Bengaluru", "bengaluru": "Bengaluru", "gurgaon": "Gurugram", "gurugram": "Gurugram",
                "bombay": "Mumbai", "mumbai": "Mumbai", "madras": "Chennai", "chennai": "Chennai",
                "calcutta": "Kolkata", "kolkata": "Kolkata", "poona": "Pune", "pune": "Pune",
                "new delhi": "Delhi", "delhi": "Delhi", "noida": "Noida", "hyderabad": "Hyderabad"}


def clean_name(raw: str) -> str:
    """Display-friendly cleaned name: noise prefix and legal suffix removed, punctuation tidied (keeps '&')."""
    s = NOISE_PREFIX.sub("", (raw or "").strip())
    s = re.sub(r"[^\w&\s]", " ", s)          # punctuation -> space (keep & as in 'L&T')
    words = s.split()
    while len(words) > 1 and words[-1].lower() in LEGAL_SUFFIX:
        words.pop()
    return " ".join(words)


def is_free_domain(domain: str) -> bool:
    labels = (domain or "").lower().split(".")
    if len(labels) < 2:
        return False
    # first label (yahoo.co.in) or the label(s) just before the TLD (mail.yahoo.com, yahoo.co.in)
    return bool(({labels[0]} | set(labels[-3:-1])) & FREE_MAIL)


def extract_domain(value: str) -> str | None:
    """Domain from an email or website; None if blank, malformed or a free-mail domain."""
    v = (value or "").strip().lower()
    if not v:
        return None
    v = v.split("@")[-1] if "@" in v else re.sub(r"^[a-z]+://", "", v)
    v = v.split("/")[0].split("?")[0].split(":")[0]
    v = re.sub(r"^www\.", "", v).strip(".")
    if "." not in v or " " in v or is_free_domain(v):
        return None
    return v


def normalise_city(raw: str) -> str:
    c = (raw or "").strip()
    return CITY_ALIASES.get(c.lower(), c)


def clean_row(row: dict) -> dict:
    """Add name_clean, domain (or None), free_mail flag and city_norm to a raw row dict."""
    contact = row.get("email_or_website") or ""
    raw_domain = (contact.split("@")[-1] if "@" in contact else contact).strip().lower()
    return {**row,
            "name_clean": clean_name(row.get("vendor_name", "")),
            "domain": extract_domain(contact),
            "free_mail_ignored": bool(contact.strip()) and is_free_domain(raw_domain),
            "city_norm": normalise_city(row.get("city", ""))}


def _self_check():
    assert clean_name("Bundl Technologies Pvt Ltd") == "Bundl Technologies"
    assert clean_name("Foo Private Limited") == "Foo"
    assert clean_name("Om Sai Transport Co.") == "Om Sai Transport"
    assert clean_name("Accounts Dept - ACME") == "ACME"
    assert clean_name("L&T") == "L&T"
    assert clean_name("Limited") == "Limited"                    # never strip a name down to nothing
    assert extract_domain("billing@example.in") == "example.in"
    assert extract_domain("https://www.example.com/path") == "example.com"
    assert extract_domain("example.com") == "example.com"
    assert extract_domain("x@gmail.com") is None
    assert extract_domain("x@yahoo.co.in") is None
    assert extract_domain("x@mail.yahoo.com") is None
    assert extract_domain("x@hotmail.com") is None and extract_domain("x@live.com") is None
    assert extract_domain("") is None and extract_domain("not an email") is None
    assert normalise_city("Bangalore") == "Bengaluru" and normalise_city("Gurgaon") == "Gurugram"
    assert normalise_city("Bombay") == "Mumbai" and normalise_city("") == ""
    assert clean_row({"vendor_name": "A Ltd", "email_or_website": "a@gmail.com", "city": "Bombay"})["free_mail_ignored"]
    print("clean.py self-check OK")


if __name__ == "__main__":
    _self_check()
