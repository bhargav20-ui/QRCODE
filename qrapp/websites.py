"""Website name suggestions and bounded public-origin checks."""
import ipaddress
import re
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor, wait
from http.client import HTTPConnection, HTTPException
from threading import BoundedSemaphore
from urllib.parse import urlsplit, urlunsplit

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator

# A local dictionary keeps partial input out of third-party search services.
DOMAINS = """
flipkart.com amazon.com amazon.in myntra.com meesho.com ajio.com snapdeal.com
bigbasket.com blinkit.com zepto.com nykaa.com tatacliq.com reliance.com
swiggy.com zomato.com dominos.co.in bookmyshow.com makemytrip.com cleartrip.com
irctc.co.in ola.com uber.com rapido.bike redbus.in goibibo.com yatra.com
google.com youtube.com gmail.com github.com gitlab.com bitbucket.org
stackoverflow.com leetcode.com hackerrank.com codechef.com codeforces.com
geeksforgeeks.org w3schools.com tutorialspoint.com python.org djangoproject.com
microsoft.com apple.com samsung.com dell.com lenovo.com adobe.com intel.com
nvidia.com oracle.com salesforce.com ibm.com cisco.com cloudflare.com
instagram.com facebook.com whatsapp.com linkedin.com pinterest.com twitter.com
snapchat.com telegram.org discord.com reddit.com quora.com tumblr.com
wikipedia.org wikimedia.org yahoo.com bing.com duckduckgo.com firefox.com
mozilla.org brave.com chrome.com netflix.com spotify.com hotstar.com
primevideo.com crunchyroll.com twitch.tv soundcloud.com disneyplus.com
openai.com chatgpt.com anthropic.com claude.ai perplexity.ai deepseek.com
huggingface.co kaggle.com notion.so canva.com figma.com slack.com zoom.us
dropbox.com paypal.com paytm.com phonepe.com razorpay.com stripe.com
coursera.org udemy.com edx.org khanacademy.org unacademy.com byjus.com
gitam.edu naukri.com indeed.com internshala.com glassdoor.com unstop.com
accenture.com infosys.com wipro.com cognizant.com capgemini.com deloitte.com
hcltech.com techmahindra.com tcs.com freshworks.com zoho.com
render.com vercel.com netlify.com heroku.com docker.com npmjs.com pypi.org
wordpress.com shopify.com godaddy.com medium.com stackexchange.com
""".split()
NAMES = {}
for domain in DOMAINS:
    NAMES.setdefault(domain.split(".")[0], domain)
CANONICAL = {"flipkart.com": "www.flipkart.com"}
validate = URLValidator(schemes=["http", "https"])
pool = ThreadPoolExecutor(max_workers=6)
slots = BoundedSemaphore(18)


class Review(ValidationError):
    def __init__(self, original, suggestion):
        self.original = original
        self.suggestion = suggestion
        super().__init__(f"Check the spelling of {original}. Did you mean {suggestion}?")


def one_edit(a, b):
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1
                                  and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long = sorted((a, b), key=len)
    return any(long[:i] + long[i+1:] == short for i in range(len(long)))


def normalize(value, accepted=()):
    if len(value.encode()) > 2000:
        raise ValidationError("Use a shorter public web address without login details.")
    if "\\" in value or any(ord(c) < 32 for c in value):
        raise ValidationError("Invalid website address.")
    bare = bool(re.fullmatch(r"[a-zA-Z0-9-]+", value))
    host = value.lower()
    if bare:
        host = NAMES.get(host, host + ".com")
        host = CANONICAL.get(host, host)
        value_url = "https://" + host
    else:
        value_url = value if "://" in value else "https://" + value
    try:
        validate(value_url)
        parts = urlsplit(value_url)
        port = parts.port
        host = (parts.hostname or "").encode("idna").decode("ascii")
    except (ValueError, UnicodeError, ValidationError):
        raise ValidationError("Enter a valid public website name or HTTP(S) link.")
    if (parts.username is not None or port not in (None, 443 if parts.scheme == "https" else 80)
            or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*", host)
            or host.endswith((".invalid", ".local", ".localhost", ".test", ".internal", ".example", ".onion"))):
        raise ValidationError("Use a public website without login details or custom ports.")
    simple = host.removeprefix("www.")
    label, _, suffix = simple.partition(".")
    if simple not in DOMAINS and (bare or value not in accepted):
        matches = [d for d in DOMAINS if len(label) >= 4 and
                   ((bare and one_edit(label, d.split(".")[0]) and d == NAMES[d.split(".")[0]])
                    or (not bare and one_edit(simple, d)))]
        if not matches and bare and label not in NAMES:
            # Unknown shorthand: never guess a destination without confirmation.
            verify([value_url])
            raise Review(value, value_url)
        if matches:
            same_suffix = [d for d in matches if d.endswith("." + suffix)]
            suggestion = (same_suffix or matches)[0]
            suggestion = CANONICAL.get(suggestion, suggestion)
            raise Review(value, urlunsplit(parts._replace(netloc=suggestion)))
    target = urlunsplit(parts._replace(netloc=host))
    if len(target.encode()) > 2000:
        raise ValidationError("This address is too long.")
    return target


def probe(scheme, host):
    """Resolve once, connect to that public address and retain TLS hostname checks."""
    port = 443 if scheme == "https" else 80
    try:
        records = socket.getaddrinfo(host + ".", port, type=socket.SOCK_STREAM)
        for _, _, _, _, address in records:
            ip = ipaddress.ip_address(address[0])
            if (not ip.is_global or ip.is_multicast or ip.is_reserved or
                    (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or
                                          ip in ipaddress.ip_network("64:ff9b::/96")))):
                return False
        # Prefer IPv4 on hosts that have no IPv6 egress.
        for family, kind, proto, _, address in sorted(records, key=lambda r: r[0])[:2]:
            conn = HTTPConnection(host, port, timeout=2)
            try:
                with socket.socket(family, kind, proto) as raw:
                    raw.settimeout(2)
                    raw.connect(address)
                    conn.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host) if scheme == "https" else raw
                    conn.request("HEAD", "/", headers={"Connection": "close", "User-Agent": "InstantQR/1.0"})
                    with conn.getresponse() as response:
                        # An access gate or disabled HEAD still proves an HTTP service exists.
                        return 200 <= response.status < 400 or response.status in (401, 403, 405)
            except (OSError, HTTPException):
                continue
            finally:
                conn.close()
    except (OSError, ValueError, UnicodeError):
        pass
    return False


def verify(targets, originals=None):
    tasks = {}
    for url in targets:
        parts = urlsplit(url)
        origin = (parts.scheme, parts.hostname)
        key = "qr-origin:" + "://".join(origin)
        if origin in tasks or cache.get(key):
            continue
        if not slots.acquire(blocking=False):
            raise ValidationError("Website checks are busy. Try again shortly.")
        job = pool.submit(probe, *origin)
        job.add_done_callback(lambda _: slots.release())
        tasks[origin] = (job, key)
    if tasks:
        wait([job for job, _ in tasks.values()], timeout=6)
    for (scheme, host), (job, key) in tasks.items():
        if not job.done() or job.exception() or not job.result():
            if originals and not host.startswith("www.") and host.count(".") == 1:
                for original, target in zip(originals, targets):
                    parts = urlsplit(target)
                    if (parts.scheme, parts.hostname) == (scheme, host):
                        alternative = urlunsplit(parts._replace(netloc="www." + host))
                        try:
                            verify([alternative])
                        except ValidationError:
                            break
                        raise Review(original, alternative)
            raise ValidationError(f"Could not verify {host}. Check the spelling or try again later. No QR code was created.")
        cache.set(key, True, timeout=60)
