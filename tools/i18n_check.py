#!/usr/bin/env python3
"""Prüft die Sprachdateien in app/static/lang/.

  python tools/i18n_check.py            Bericht: fehlende/überzählige Texte, Platzhalter
  python tools/i18n_check.py --new sv   neue Sprachdatei sv.json als Vorlage anlegen

Die Schlüssel sind die deutschen Originaltexte. Als Referenz dient en.json
(vollständigste Übersetzung). Platzhalter {0}, {1} … müssen in der Übersetzung
genauso vorkommen wie im Original.
"""
import json
import re
import sys
from pathlib import Path

LANG = Path(__file__).resolve().parent.parent / "app" / "static" / "lang"
REF = "en"
PH = re.compile(r"\{\d+\}")
CODE = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")


def load(code):
    """Sprachdatei als dict."""
    return json.loads((LANG / f"{code}.json").read_text(encoding="utf-8"))


def main(argv):
    if len(argv) == 3 and argv[1] == "--new":
        code = argv[2]
        if not CODE.match(code) or code == "de":
            sys.exit("Ungültiger Sprachcode (z. B. sv, pt-BR)")
        dst = LANG / f"{code}.json"
        if dst.exists():
            sys.exit(f"{dst.name} gibt es schon")
        ref = load(REF)
        ref["_name"] = "<Name der Sprache in der Sprache selbst>"
        dst.write_text(json.dumps(ref, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{dst} angelegt (englische Texte als Vorlage, bitte übersetzen)")
        return 0
    ref = {k for k in load(REF) if not k.startswith("_")}
    bad = 0
    for f in sorted(LANG.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        keys = {k for k in d if not k.startswith("_")}
        miss, extra = sorted(ref - keys), sorted(keys - ref)
        ph = [k for k in keys if sorted(PH.findall(k)) != sorted(PH.findall(str(d[k])))]
        empty = [k for k in keys if not str(d[k]).strip()]
        print(f"{f.stem:6} {d.get('_name', '?'):12} {len(keys):5} Texte, fehlend {len(miss)}, "
              f"überzählig {len(extra)}, Platzhalter falsch {len(ph)}, leer {len(empty)}")
        for k in miss[:20]:
            print("   fehlt:", k)
        for k in ph + empty:
            print("   prüfen:", k)
        bad += len(ph) + len(empty)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
