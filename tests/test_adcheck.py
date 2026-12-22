"""Domänenbenutzer: absolute Sitzungsdauer und regelmäßige Neuprüfung (app/adcheck.py) gegen ein LDAP-Mock (ldap3 MOCK_SYNC)."""
import os
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ldap3 import MOCK_SYNC, Connection, Server  # noqa: E402

from app.web import guard  # noqa: E402
from app import adcheck, apitokens, auth, store  # noqa: E402

BASE = "dc=firma,dc=local"
ANNA = f"cn=Anna,ou=u,{BASE}"


def filetime(ts):
    return str(int((ts + 11644473600) * 1e7))


class Dir:
    """Verzeichnis-Zustand, aus dem jede Verbindung neu aufgebaut wird (wie ein echter DC zwischen zwei Prüfungen)."""
    def __init__(self):
        self.reachable = True
        self.users = {"anna": {"uac": "512", "pwd": filetime(time.time() - 86400), "exp": "0", "display": "Anna A"}}
        self.groups = {"Collector-Admins": [ANNA], "Collector-Betrachter": []}

    def conn(self):
        c = Connection(Server("fake"), user=f"cn=svc,{BASE}", password="pw", client_strategy=MOCK_SYNC)
        c.strategy.add_entry(f"cn=svc,{BASE}", {"userPassword": "pw", "objectClass": "user", "sAMAccountName": "svc"})
        for name, u in self.users.items():
            c.strategy.add_entry(f"cn={name.capitalize()},ou=u,{BASE}", {
                "objectClass": "user", "sAMAccountName": name, "displayName": u["display"],
                "mail": u.get("mail", f"{name}@firma.local"),
                "userAccountControl": u["uac"], "pwdLastSet": u["pwd"], "accountExpires": u["exp"]})
        for g, members in self.groups.items():
            attrs = {"objectClass": "group", "cn": g, "sAMAccountName": g}
            if members:
                attrs["member"] = members
            c.strategy.add_entry(f"cn={g},ou=g,{BASE}", attrs)
        c.bind()
        return c


@pytest.fixture()
def ad(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "collector.db"))
    monkeypatch.setattr(store, "_db", None)
    auth._FAILS.clear()
    store.db()
    d = Dir()

    def fake_bind(cfg, user, password):
        if not d.reachable:
            raise auth.LoginError("Domänencontroller nicht erreichbar: timeout")
        return d.conn()
    monkeypatch.setattr(auth, "_bind", fake_bind)
    store.set_setting("ldap", {**auth.LDAP_DEFAULT, "enabled": True, "server": "dc01", "base_dn": BASE,
                               "bind_user": "svc@firma.local", "bind_password": "pw",
                               "group_admin": "Collector-Admins", "group_viewer": "Collector-Betrachter"})
    adcheck.state.update(last_run=None, ok=None, error="", checked=0, blocked=0, unreachable_since=None)
    uid = auth.create_user({"username": "anna", "role": "admin", "source": "ad"})
    auth.update_user(uid, {"last_login": time.time(), "ad_checked": time.time()})
    sess = auth.new_session(uid)
    tok, _ = apitokens.create(uid, "n8n", "read")
    yield d, uid, sess, tok
    if store._db is not None:
        store._db.close()
    store._db = None


def actions():
    return [(a["username"], a["action"], a["detail"]) for a in auth.list_audit()]


def test_ok_keeps_access_and_updates_check(ad):
    d, uid, sess, tok = ad
    auth.update_user(uid, {"ad_checked": 1.0})
    st = adcheck.run_once()
    assert st["ok"] and st["checked"] == 1 and st["blocked"] == 0
    assert auth.session_user(sess)["username"] == "anna"
    assert apitokens.check(tok)
    assert auth.get_user(uid)["ad_checked"] > time.time() - 5
    assert auth.get_user(uid)["display"] == "Anna A"


def test_disabled_in_domain_blocks_then_reenable(ad):
    d, uid, sess, tok = ad
    d.users["anna"]["uac"] = "514"
    st = adcheck.run_once()
    assert st["blocked"] == 1
    assert auth.session_user(sess) is None and apitokens.check(tok) is None
    assert auth.get_user(uid)["ad_block"] == "Domänenkonto deaktiviert"
    assert any(a[1] == "Zugang gesperrt" and "1 Sitzung(en) beendet, 1 API-Token(s) gesperrt" in a[2] for a in actions())
    adcheck.run_once()   # zweite Runde: kein doppelter Eintrag
    assert sum(a[1] == "Zugang gesperrt" for a in actions()) == 1
    d.users["anna"]["uac"] = "512"
    adcheck.run_once()
    assert apitokens.check(tok) and not auth.get_user(uid)["ad_block"]
    assert any(a[1] == "Zugang wieder freigegeben" for a in actions())
    assert auth.session_user(sess) is None   # Sitzung bleibt beendet


def test_deleted_and_expired_account(ad):
    d, uid, sess, tok = ad
    d.users["anna"]["exp"] = filetime(time.time() - 3600)
    adcheck.run_once()
    assert auth.get_user(uid)["ad_block"] == "Domänenkonto abgelaufen" and apitokens.check(tok) is None
    d.users["anna"]["exp"] = "9223372036854775807"   # „nie“
    adcheck.run_once()
    assert apitokens.check(tok)
    del d.users["anna"]
    adcheck.run_once()
    assert auth.get_user(uid)["ad_block"] == "Domänenkonto nicht mehr vorhanden" and apitokens.check(tok) is None


def test_group_removed_and_role_change(ad):
    d, uid, sess, tok = ad
    d.groups["Collector-Admins"] = []
    d.groups["Collector-Betrachter"] = [ANNA]
    adcheck.run_once()
    assert auth.get_user(uid)["role"] == "betrachter"
    assert auth.session_user(sess)["role"] == "betrachter"
    assert any(a[1] == "Rolle aus Gruppen geändert" and "Admin → Betrachter" in a[2] for a in actions())
    d.groups["Collector-Betrachter"] = []
    adcheck.run_once()
    assert auth.get_user(uid)["ad_block"] == "in keiner der eingetragenen Gruppen mehr"
    assert auth.session_user(sess) is None and apitokens.check(tok) is None


def test_password_changed_ends_sessions_only(ad):
    d, uid, sess, tok = ad
    d.users["anna"]["pwd"] = filetime(time.time() + 5)
    adcheck.run_once()
    assert auth.session_user(sess) is None
    assert apitokens.check(tok)
    assert any("Passwort in der Domäne geändert" in a[2] for a in actions())
    sess2 = auth.new_session(uid)
    time.sleep(0.01)
    d.users["anna"]["pwd"] = filetime(time.time() - 60)   # vor der neuen Sitzung
    adcheck.run_once()
    assert auth.session_user(sess2)


def test_unreachable_grace(ad):
    d, uid, sess, tok = ad
    d.reachable = False
    st = adcheck.run_once()
    assert st["ok"] is False and "nicht erreichbar" in st["error"]
    assert auth.session_user(sess) and apitokens.check(tok)   # innerhalb der Kulanzzeit
    assert sum(a[1] == "Neuprüfung fehlgeschlagen" for a in actions()) == 1
    adcheck.run_once()
    assert sum(a[1] == "Neuprüfung fehlgeschlagen" for a in actions()) == 1
    old = time.time() - (15 * 60 + 24 * 3600) - 10
    auth.update_user(uid, {"ad_checked": old, "last_login": old})
    store.set_setting("ad_recheck_since", 0)
    assert apitokens.check(tok) is None
    adcheck.run_once()
    with store._lock:
        assert not store.db().execute("SELECT 1 FROM sessions WHERE user_id=?", (uid,)).fetchone()
    d.reachable = True
    adcheck.run_once()
    assert apitokens.check(tok)
    assert any(a[1] == "Neuprüfung wieder erfolgreich" for a in actions())


def test_absolute_session_limit_only_for_ad(ad):
    d, uid, sess, tok = ad
    local = auth.create_user({"username": "lokal", "role": "admin", "pw_hash": auth.hash_pw("geheim123")})
    ls = auth.new_session(local)
    with store._lock:
        store.db().execute("UPDATE sessions SET created=?", (time.time() - 13 * 3600,))
        store.db().commit()
    assert auth.session_user(sess) is None
    assert auth.session_user(ls)["username"] == "lokal"
    cfg = auth.ldap_settings()
    store.set_setting("ldap", {**cfg, "session_max_h": 0})
    s2 = auth.new_session(uid)
    with store._lock:
        store.db().execute("UPDATE sessions SET created=?", (time.time() - 100 * 3600,))
        store.db().commit()
    assert auth.session_user(s2)


def test_without_service_account_and_ldap_off(ad):
    d, uid, sess, tok = ad
    cfg = auth.ldap_settings()
    store.set_setting("ldap", {**cfg, "bind_user": ""})
    auth.update_user(uid, {"ad_checked": 1.0, "last_login": 1.0})
    assert not auth.recheck_active()
    assert adcheck.run_once()["ok"] is None
    assert apitokens.check(tok) and auth.session_user(sess)   # wie bisher: keine Neuprüfung möglich
    store.set_setting("ldap", {**cfg, "enabled": False})
    assert apitokens.check(tok) is None and auth.session_user(sess) is None


def test_login_clears_block(ad, monkeypatch):
    d, uid, sess, tok = ad
    auth.update_user(uid, {"ad_block": "Domänenkonto deaktiviert"})
    monkeypatch.setattr(auth, "ldap_authenticate",
                        lambda cfg, u, p: {"username": "anna", "display": "Anna", "role": "bearbeiter"})
    u = auth.login("anna", "pw")
    assert u["role"] == "bearbeiter" and not u["ad_block"] and apitokens.check(tok)


def test_api_settings_and_recheck(ad):
    from fastapi.testclient import TestClient
    from app import main
    d, uid, sess, tok = ad
    adm = auth.create_user({"username": "admin", "pw_hash": auth.hash_pw("geheim123"), "role": "admin"})
    c = TestClient(main.app)
    c.cookies.set(guard.COOKIE, auth.new_session(adm))
    h = {"X-DC": "1"}
    g = c.get("/api/auth/ldap", headers=h).json()
    assert g["session_max_h"] == 12 and g["recheck_min"] == 15 and g["offline_grace_h"] == 24
    assert g["recheck_state"]["active"] and g["bind_password"] != "pw"
    body = {k: v for k, v in g.items() if k != "recheck_state"}
    assert c.put("/api/auth/ldap", json={**body, "recheck_min": 3}, headers=h).status_code == 400
    assert c.put("/api/auth/ldap", json={**body, "offline_grace_h": -1}, headers=h).status_code == 422
    assert c.put("/api/auth/ldap", json={**body, "recheck_min": 30}, headers=h).status_code == 200
    assert auth.ldap_settings()["recheck_min"] == 30 and auth.ldap_settings()["bind_password"] == "pw"
    d.users["anna"]["uac"] = "514"
    r = c.post("/api/auth/ldap/recheck", headers=h).json()
    assert r["ok"] and r["blocked_users"] == ["anna"]
    users = {u["username"]: u for u in c.get("/api/users", headers=h).json()["users"]}
    assert users["anna"]["ad_block"] == "Domänenkonto deaktiviert" and users["admin"]["ad_block"] == ""
    # mit API-Token nicht erreichbar
    t, _ = apitokens.create(adm, "x", "write")
    assert c.post("/api/auth/ldap/recheck", headers={"Authorization": f"Bearer {t}"}, cookies={}).status_code in (401, 403)


def test_migration_old_db(tmp_path, monkeypatch):
    p = tmp_path / "collector.db"
    c = sqlite3.connect(p)
    c.executescript("""
    CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
        display TEXT NOT NULL DEFAULT '', pw_hash TEXT NOT NULL DEFAULT '', role TEXT NOT NULL DEFAULT 'betrachter',
        source TEXT NOT NULL DEFAULT 'lokal', enabled INTEGER NOT NULL DEFAULT 1, views TEXT NOT NULL DEFAULT '[]',
        last_login REAL, lang TEXT NOT NULL DEFAULT '');
    CREATE TABLE sessions (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires REAL NOT NULL);
    INSERT INTO users(username, role, source) VALUES ('anna', 'admin', 'ad'), ('bob', 'admin', 'lokal');
    """)
    c.execute("INSERT INTO sessions VALUES ('h', 1, ?)", (time.time() + 3600,))
    c.commit()
    c.close()
    monkeypatch.setattr(store, "DB_PATH", str(p))
    monkeypatch.setattr(store, "_db", None)
    try:
        db = store.db()
        rows = {r["username"]: r for r in db.execute("SELECT * FROM users")}
        assert rows["anna"]["ad_checked"] > time.time() - 60 and rows["bob"]["ad_checked"] is None
        assert rows["anna"]["ad_block"] == ""
        s = db.execute("SELECT * FROM sessions").fetchone()
        assert abs(s["created"] - (time.time() + 3600 - 12 * 3600)) < 60
    finally:
        store._db.close()
        store._db = None


def test_must_change_password_ends_sessions(ad):
    """pwdLastSet = 0 („muss Kennwort ändern“): Sitzungen enden sofort, Tokens bleiben, Zugang nicht gesperrt."""
    d, uid, sess, tok = ad
    d.users["anna"]["pwd"] = "0"
    st = adcheck.run_once()
    assert st["ok"] and st["blocked"] == 0
    assert auth.session_user(sess) is None and apitokens.check(tok)
    assert sum("Kennwort muss in der Domäne geändert werden" in a[2] for a in actions()) == 1
    adcheck.run_once()   # ohne Sitzung kein weiterer Eintrag
    assert sum("Kennwort muss in der Domäne geändert werden" in a[2] for a in actions()) == 1


def test_recheck_with_custom_filter_uses_login_name(ad):
    """Eigener Benutzerfilter auf mail: die Neuprüfung sucht mit dem Anmeldenamen, nicht mit dem sAMAccountName."""
    d, uid, sess, tok = ad
    cfg = auth.ldap_settings()
    store.set_setting("ldap", {**cfg, "user_filter": "(&(objectClass=user)(mail={user}))"})
    auth.update_user(uid, {"ad_login": "anna@firma.local"})
    st = adcheck.run_once()
    assert st["ok"] and st["blocked"] == 0 and auth.session_user(sess) and apitokens.check(tok)
    # ohne gemerkten Anmeldenamen (Benutzer aus v0.25.0) findet der Filter nichts -> wie bisher gesperrt
    auth.update_user(uid, {"ad_login": ""})
    assert adcheck.run_once()["blocked"] == 1
    # Treffer mit fremdem Kontonamen (Adresse inzwischen bei jemand anderem) zählt nie für diesen Benutzer
    auth.update_user(uid, {"ad_login": "anna@firma.local", "ad_block": ""})
    d.users["anna"]["mail"] = "alt@firma.local"
    d.users["berta"] = {"uac": "512", "pwd": filetime(time.time() - 86400), "exp": "0", "display": "Berta",
                        "mail": "anna@firma.local"}
    d.groups["Collector-Admins"].append(f"cn=Berta,ou=u,{BASE}")
    adcheck.run_once()
    assert auth.get_user(uid)["ad_block"] == "Domänenkonto nicht mehr vorhanden"


def test_login_stores_login_name(ad):
    d, uid, sess, tok = ad
    cfg = auth.ldap_settings()
    store.set_setting("ldap", {**cfg, "user_filter": "(&(objectClass=user)(mail={user}))"})
    u = auth.login("anna@firma.local", "pw")
    assert u["username"] == "anna" and u["ad_login"] == "anna@firma.local"
    assert adcheck.run_once()["blocked"] == 0


def test_blocked_token_does_not_count_as_guess(ad):
    """Echtes Token eines gesperrten Domänenbenutzers sperrt nicht die Adresse für andere Tokens."""
    from fastapi.testclient import TestClient
    from app import main
    d, uid, sess, tok = ad
    auth.update_user(uid, {"ad_block": "Domänenkonto deaktiviert"})
    c = TestClient(main.app)
    for _ in range(25):
        assert c.get("/api/status", headers={"Authorization": "Bearer " + tok}).status_code == 401
    assert not auth.locked("token:testclient")
    for _ in range(25):
        c.get("/api/status", headers={"Authorization": "Bearer dct_" + "x" * 40})
    assert auth.locked("token:testclient")
    auth._FAILS.clear()   # Sperre nicht in andere Tests mitnehmen
