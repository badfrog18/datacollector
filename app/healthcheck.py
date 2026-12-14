"""Docker-HEALTHCHECK: /health über HTTP oder HTTPS abfragen.

Standard: Lebenszeichen – der Container gilt als gesund, solange die Weboberfläche antwortet
(auch bei Zustand "fail", z. B. Datenbank nicht erreichbar; ein Neustart des Collectors hilft dann nicht).
Mit HEALTHCHECK_STRICT=1 gilt "fail" (HTTP 503) als ungesund.
"""
import os
import ssl
import sys
import urllib.error
import urllib.request

port = os.environ.get("PORT", "8080")
strict = os.environ.get("HEALTHCHECK_STRICT", "").strip().lower() in ("1", "true", "yes", "ja")
for url, ctx in ((f"http://127.0.0.1:{port}/health", None),
                 (f"https://127.0.0.1:{port}/health", ssl._create_unverified_context())):
    try:
        urllib.request.urlopen(url, timeout=4, context=ctx)
        sys.exit(0)
    except urllib.error.HTTPError as e:
        if e.code == 503:
            sys.exit(1 if strict else 0)
    except Exception:
        pass
sys.exit(1)
