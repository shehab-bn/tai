import sqlite3

from cryptography.fernet import Fernet

from tosai.core import brain_cache


def test_public_faq_cache_scope_expiry_privacy_and_purge():
    con = sqlite3.connect(":memory:")
    brain_cache.initialize(con)
    cipher = Fernet(Fernet.generate_key())
    key = b"synthetic-index-key"
    request = {"route": "faq", "question": "Where is the sample manual?"}
    brain_cache.save_approved(con, 1, cipher, key, **request, answer="First answer", ttl=10, now=100)
    brain_cache.save_approved(con, 2, cipher, key, **request, answer="Second answer", ttl=20, now=100)

    def fetch(org=1, **changes):
        options = {**request, "enabled": True, "public_context": True, "now": 109, **changes}
        return brain_cache.lookup(con, org, cipher, key, **options)

    assert fetch() == "First answer"
    assert fetch(2) == "Second answer"
    assert fetch(3) is None
    assert fetch(route="other") is None
    assert fetch(question="Different question") is None
    assert fetch(now=110) is None
    assert fetch(enabled=False) is None
    assert fetch(public_context=False) is None
    dump = "\n".join(con.iterdump())
    assert request["question"] not in dump and "First answer" not in dump
    assert brain_cache.purge(con, 1) == 1
    assert fetch() is None
    assert fetch(2) == "Second answer"
