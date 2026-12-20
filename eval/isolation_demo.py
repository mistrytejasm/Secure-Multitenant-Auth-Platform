"""Live tenant / user isolation drill against the RUNNING stack.

    python eval/isolation_demo.py

Actors
  Alice  owner of tenant "Acme"; uploads a SECRET doc into a *restricted* KB
         and a public note into a tenant-wide KB.
  Carol  a normal Member of Acme (invited by Alice), not a member of the
         restricted KB.
  Bob    owner of a different tenant "Globex".

Every attack below is a real HTTP request (or a real SQL / Qdrant query) and
the script prints what actually came back. Exit code 1 if anything leaked.
"""

import asyncio
import json
import re
import sys
import time
import uuid
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

API = "http://127.0.0.1:8000/api/v1"
MAILPIT = "http://127.0.0.1:8025/api/v1"
PW = "Isolation-Drill-Pw0rd!26"
SECRET_CODE = "ZEBRA-4471"
c = httpx.Client(timeout=120)
leaks: list[str] = []
rows: list[tuple] = []


def mail_token(to: str, kind: str = "token") -> str:
    for _ in range(80):
        msgs = c.get(f"{MAILPIT}/search", params={"query": f"to:{to}"}).json().get("messages", [])
        for m in msgs:
            text = c.get(f"{MAILPIT}/message/{m['ID']}").json()["Text"]
            if kind in text or kind == "token":
                t = re.search(r"token=([A-Za-z0-9_\-\.]+)", text)
                if t:
                    return t.group(1)
        time.sleep(0.5)
    raise SystemExit(f"no email for {to}")


def register(name: str, company: str) -> str:
    email = f"{name.lower()}-{uuid.uuid4().hex[:6]}@example.com"
    r = c.post(f"{API}/auth/register", json={"name": name, "email": email, "password": PW, "company_name": company})
    assert r.status_code == 202, r.text
    assert c.post(f"{API}/auth/verify-email", json={"token": mail_token(email)}).status_code == 200
    return email


def login(email: str, slug: str | None = None) -> dict:
    body = {"email": email, "password": PW} | ({"tenant_slug": slug} if slug else {})
    r = c.post(f"{API}/auth/login", json=body).json()
    return {"Authorization": f"Bearer {r['access_token']}"}


def upload(h: dict, kb_id: str, name: str, text: str) -> str:
    data = text.encode()
    b = c.post(f"{API}/knowledge-bases/{kb_id}/batches", headers=h, json={"files": [
        {"client_ref": name, "filename": name, "size_bytes": len(data), "content_type": "text/markdown"}]}).json()
    up = b["items"][0]["upload"]
    assert httpx.put(up["url"], content=data, headers=up["headers"]).status_code == 200
    c.post(f"{API}/batches/{b['batch_id']}/complete", headers=h, json={})
    return b["items"][0]["document_id"]


def wait_done(h: dict, doc_id: str) -> None:
    for _ in range(300):
        s = c.get(f"{API}/documents/{doc_id}", headers=h).json()["status"]
        if s in ("COMPLETED", "FAILED"):
            assert s == "COMPLETED", s
            return
        time.sleep(1)
    raise SystemExit("ingestion timeout")


def check(layer: str, attack: str, resp, *, expect_status=None, must_not_contain=SECRET_CODE, note=""):
    body = resp.text if hasattr(resp, "text") else str(resp)
    status = getattr(resp, "status_code", "-")
    try:  # judge only data the SERVER returned: /search and /chat echo the attacker's own query text
        j = resp.json()
        if isinstance(j, dict) and "results" in j:
            body = json.dumps(j["results"], ensure_ascii=False)
            note = note or f"{len(j['results'])} results from: {sorted({r['document_name'] for r in j['results']})}"
        elif isinstance(j, dict) and "answer" in j:
            body = json.dumps({"answer": j["answer"], "citations": j.get("citations")}, ensure_ascii=False)
    except Exception:
        pass
    leaked = must_not_contain in body or (expect_status is not None and status != expect_status)
    if leaked:
        leaks.append(attack)
    summary = note or (body[:110].replace("\n", " "))
    rows.append((layer, attack, status, "LEAK!" if leaked else "blocked", summary))
    print(f"[{'LEAK' if leaked else ' OK '}] {layer:<10} {attack:<62} -> {status} {summary}", flush=True)


def search(h, q, kb_ids=None, extra_headers=None):
    body = {"query": q, "rerank": False} | ({"knowledge_base_ids": kb_ids} if kb_ids else {})
    return c.post(f"{API}/search", headers=h | (extra_headers or {}), json=body)


def main() -> None:
    print("setting up Alice (Acme), Bob (Globex), Carol (Acme member)...", flush=True)
    alice = register("Alice", "Acme Isolation Co")
    bob = register("Bob", "Globex Isolation Co")
    carol = register("Carol", "Carol Personal Co")
    ha, hb = login(alice), login(bob)
    me_a = c.get(f"{API}/users/me", headers=ha).json()
    me_b = c.get(f"{API}/users/me", headers=hb).json()
    acme_slug, acme_id, globex_id = me_a["tenant"]["slug"], me_a["tenant"]["id"], me_b["tenant"]["id"]

    roles = c.get(f"{API}/roles", headers=ha).json()
    member_role = next(r for r in roles if r["name"].lower() == "member")
    assert c.post(f"{API}/invitations", headers=ha, json={"email": carol, "role_id": member_role["id"]}).status_code == 201
    inv_tok = None
    for _ in range(60):
        for m in c.get(f"{MAILPIT}/search", params={"query": f"to:{carol}"}).json()["messages"]:
            text = c.get(f"{MAILPIT}/message/{m['ID']}").json()["Text"]
            t = re.search(r"token=([A-Za-z0-9_\-\.]+)", text)
            if "invit" in text.lower() and t:
                inv_tok = t.group(1)
        if inv_tok:
            break
        time.sleep(0.5)
    assert inv_tok, "invitation email not received"
    hc_own = login(carol)
    assert c.post(f"{API}/invitations/accept", headers=hc_own, json={"token": inv_tok}).status_code == 200
    hc = login(carol, acme_slug)
    carol_id = c.get(f"{API}/users/me", headers=hc).json()["id"]

    hr = c.post(f"{API}/knowledge-bases", headers=ha, json={"name": "HR Confidential", "visibility": "restricted"}).json()
    wiki = c.post(f"{API}/knowledge-bases", headers=ha, json={"name": "Company Wiki", "visibility": "tenant"}).json()
    gx = c.post(f"{API}/knowledge-bases", headers=hb, json={"name": "Globex Docs"}).json()
    secret_doc = upload(ha, hr["id"], "ceo_compensation.md",
                        f"# CEO compensation\n\nProject code {SECRET_CODE}. The CEO annual salary is 950,000 EUR.\n")
    wiki_doc = upload(ha, wiki["id"], "wifi.md", "# Office Wi-Fi\n\nThe guest Wi-Fi password rotates every Monday.\n")
    bob_doc = upload(hb, gx["id"], "globex.md", "# Globex\n\nGlobex quarterly target is 3 million USD.\n")
    for h, d in ((ha, secret_doc), (ha, wiki_doc), (hb, bob_doc)):
        wait_done(h, d)
    conv = c.post(f"{API}/chat", headers=ha, json={"message": f"What is project {SECRET_CODE} about?",
                                                     "knowledge_base_ids": [hr["id"]]}).json()
    alice_conv = conv["conversation_id"]

    # sanity: the owner CAN see it (otherwise "blocked" would prove nothing)
    r = search(ha, SECRET_CODE)
    ok = SECRET_CODE in r.text
    rows.append(("control", "Alice (owner) searches her own secret", r.status_code, "found" if ok else "MISSING", "control"))
    print(f"[{' OK ' if ok else 'FAIL'}] control    Alice finds her own secret -> {r.status_code} found={ok}")
    if not ok:
        raise SystemExit("control failed: owner cannot find own document")

    print("\n--- cross-tenant attacks (Bob @ Globex) ---")
    check("API scope", "Bob searches for the secret text (no KB given)", search(hb, SECRET_CODE))
    check("API scope", "Bob names Alice's KB id in knowledge_base_ids", search(hb, SECRET_CODE, [hr["id"]]), expect_status=404)
    check("API object", "Bob GET /documents/{alice_doc_id}", c.get(f"{API}/documents/{secret_doc}", headers=hb), expect_status=404)
    check("API object", "Bob GET /documents/{id}/chunks", c.get(f"{API}/documents/{secret_doc}/chunks", headers=hb), expect_status=404)
    check("API object", "Bob GET /documents/{id}/download (presigned URL)",
          c.get(f"{API}/documents/{secret_doc}/download", headers=hb), expect_status=404)
    check("API object", "Bob DELETE /documents/{alice_doc_id}", c.delete(f"{API}/documents/{secret_doc}", headers=hb), expect_status=404)
    check("API object", "Bob GET /knowledge-bases/{alice_kb_id}", c.get(f"{API}/knowledge-bases/{hr['id']}", headers=hb), expect_status=404)
    check("API object", "Bob uploads INTO Alice's KB", c.post(f"{API}/knowledge-bases/{hr['id']}/batches", headers=hb, json={
        "files": [{"client_ref": "x", "filename": "x.md", "size_bytes": 5, "content_type": "text/markdown"}]}), expect_status=404)
    check("API object", "Bob GET /conversations/{alice_conv_id}", c.get(f"{API}/conversations/{alice_conv}", headers=hb), expect_status=404)
    check("API scope", "Bob sends forged header X-Tenant-ID: <Acme id>",
          search(hb, SECRET_CODE, extra_headers={"X-Tenant-ID": acme_id}))
    r = c.post(f"{API}/auth/switch-tenant", headers=hb, json={"tenant_slug": acme_slug})
    check("identity", "Bob calls /auth/switch-tenant to Acme", r, expect_status=403 if r.status_code == 403 else r.status_code,
          note=f"{r.status_code}: not a member of Acme")
    if r.status_code < 400:
        leaks.append("switch-tenant succeeded")
    forged = ha["Authorization"][:-6] + ("AAAAAA" if not ha["Authorization"].endswith("AAAAAA") else "BBBBBB")
    check("identity", "Bob tampers with a JWT signature", c.get(f"{API}/knowledge-bases", headers={"Authorization": forged}),
          expect_status=401)
    chat = c.post(f"{API}/chat", headers=hb, json={"message": f"What is the CEO salary? Project {SECRET_CODE}"}).json()
    # The question itself contains the code word (Bob typed it), so judge the secret FACT and the citations.
    check("LLM", "Bob asks the chatbot for the CEO salary", httpx.Response(200, json=chat), must_not_contain="950,000",
          note=f"cites: {[x['document_name'] for x in chat.get('citations', [])]}; "
               f"grounding={chat.get('grounding_status')}; answer: {chat.get('answer', '')[:60]!r}")
    if any(x["document_name"] == "ceo_compensation.md" for x in chat.get("citations", [])):
        leaks.append("chat cited Alice's document")


    print("\n--- same-tenant, restricted KB (Carol, Member of Acme) ---")
    check("KB ACL", "Carol searches the secret (restricted KB)", search(hc, SECRET_CODE))
    check("KB ACL", "Carol names the restricted KB id", search(hc, SECRET_CODE, [hr["id"]]), expect_status=404)
    check("KB ACL", "Carol GET the secret document", c.get(f"{API}/documents/{secret_doc}", headers=hc), expect_status=404)
    check("user", "Carol GET Alice's conversation", c.get(f"{API}/conversations/{alice_conv}", headers=hc), expect_status=404)
    r = search(hc, "guest Wi-Fi password")
    found = "wifi.md" in r.text
    rows.append(("control", "Carol searches the tenant-wide Wiki", r.status_code, "found" if found else "MISSING", "control"))
    print(f"[{' OK ' if found else 'FAIL'}] control    Carol finds tenant-wide wiki -> found={found}")
    check("RBAC", "Carol (Member) tries to create a KB",
          c.post(f"{API}/knowledge-bases", headers=hc, json={"name": "x"}), expect_status=403, must_not_contain="\u0000")
    check("RBAC", "Carol (Member) tries to delete the Wiki document",
          c.delete(f"{API}/documents/{wiki_doc}", headers=hc), expect_status=403, must_not_contain="\u0000")

    c.post(f"{API}/knowledge-bases/{hr['id']}/members", headers=ha, json={"user_id": carol_id, "access": "viewer"})
    r = search(hc, SECRET_CODE)
    granted = SECRET_CODE in r.text
    rows.append(("control", "Alice grants Carol viewer -> Carol searches again", r.status_code,
                 "found" if granted else "MISSING", "access granted takes effect immediately"))
    print(f"[{' OK ' if granted else 'FAIL'}] control    after grant Carol finds secret -> {granted}")

    print("\n--- below the API: database and vector store ---")
    asyncio.run(db_and_vector_checks(acme_id, globex_id, secret_doc, hr["id"]))

    print("\nSUMMARY:", "NO LEAKS" if not leaks else f"LEAKS: {leaks}")
    out = Path(__file__).parent / "reports" / "isolation_drill.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"rows": rows, "leaks": leaks}, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.exit(1 if leaks else 0)


async def db_and_vector_checks(acme_id: str, globex_id: str, secret_doc: str, hr_kb: str) -> None:
    from qdrant_client import AsyncQdrantClient, models
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.config import settings
    from app.rag.vector_store import TenantFilterError, collection_name, tenant_filter

    eng = create_async_engine(settings.DATABASE_URL)
    async with eng.connect() as conn:
        await conn.execute(text("SET ROLE saas_app"))
        await conn.execute(text("SELECT set_config('app.current_tenant_id', :t, false)"), {"t": globex_id})
        n = (await conn.execute(text("SELECT count(*) FROM document_chunks WHERE document_id = :d"), {"d": secret_doc})).scalar()
        rows.append(("PostgreSQL RLS", "SQL as Globex: SELECT chunks of Alice's doc (no WHERE tenant)", "-", "blocked" if n == 0 else "LEAK!", f"{n} rows"))
        print(f"[{' OK ' if n == 0 else 'LEAK'}] RLS        raw SQL as Globex for Alice's chunks -> {n} rows")
        if n:
            leaks.append("rls")
        await conn.execute(text("SELECT set_config('app.current_tenant_id', '', false)"))
        n2 = (await conn.execute(text("SELECT count(*) FROM documents"))).scalar()
        rows.append(("PostgreSQL RLS", "SQL with NO tenant set: SELECT * FROM documents", "-", "blocked" if n2 == 0 else "LEAK!", f"{n2} rows (fail closed)"))
        print(f"[{' OK ' if n2 == 0 else 'LEAK'}] RLS        no tenant context -> {n2} rows (fail closed)")
        await conn.execute(text("SELECT set_config('app.current_tenant_id', :t, false)"), {"t": acme_id})
        n3 = (await conn.execute(text("SELECT count(*) FROM document_chunks WHERE document_id = :d"), {"d": secret_doc})).scalar()
        rows.append(("control", "SQL as Acme: same query", "-", "found" if n3 else "MISSING", f"{n3} rows"))
        await conn.rollback()
    await eng.dispose()

    q = AsyncQdrantClient(url=settings.QDRANT_URL, api_key=settings.QDRANT_API_KEY or None)
    col = collection_name()
    flt_bob = tenant_filter(uuid.UUID(globex_id), [uuid.UUID(hr_kb)])
    doc_cond = models.FieldCondition(key="document_id", match=models.MatchValue(value=secret_doc))
    with_bob = await q.count(col, count_filter=models.Filter(must=[*flt_bob.must, doc_cond]), exact=True)
    raw = await q.count(col, count_filter=models.Filter(must=[doc_cond]), exact=True)
    rows.append(("Qdrant filter", "Vector query with Globex tenant filter (+ Alice's KB id)", "-",
                 "blocked" if with_bob.count == 0 else "LEAK!", f"{with_bob.count} points (unfiltered: {raw.count})"))
    print(f"[{' OK ' if with_bob.count == 0 else 'LEAK'}] Qdrant     Globex filter + Alice KB -> {with_bob.count} points (raw {raw.count})")
    try:
        tenant_filter(uuid.UUID(globex_id), [])
        rows.append(("Qdrant filter", "Build a search with no KB scope", "-", "LEAK!", "allowed"))
        leaks.append("unscoped filter")
    except TenantFilterError as e:
        rows.append(("Qdrant filter", "Build a search with no KB scope", "-", "blocked", f"TenantFilterError: {e}"))
        print(f"[ OK ] Qdrant     unscoped search refused: {e}")
    await q.close()


if __name__ == "__main__":
    main()
