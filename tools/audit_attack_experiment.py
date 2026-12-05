import hashlib, json, tempfile, shutil, sqlite3
from eon.store import Store

def fresh(n=6):
    d = tempfile.mkdtemp(); s = Store(d)
    for i in range(n): s.audit("t", f"a{i}", {"i": i})
    return d, s

def rehash(db, start=1):
    """what an attacker holding the file and this source code can do: recompute every hash from row `start` on"""
    prev = "0"*64 if start == 1 else db.execute("SELECT hash FROM audit WHERE id=?", (start-1,)).fetchone()[0]
    for r in db.execute("SELECT id,ts,actor,action,detail_json FROM audit WHERE id>=? ORDER BY id", (start,)).fetchall():
        h = hashlib.sha256(f"{prev}|{r[1]!r}|{r[2]}|{r[3]}|{r[4]}".encode()).hexdigest()
        db.execute("UPDATE audit SET prev_hash=?, hash=? WHERE id=?", (prev, h, r[0])); prev = h
    db.commit()

def head(s):
    r = s.db.execute("SELECT COUNT(*),max(id),(SELECT hash FROM audit ORDER BY id DESC LIMIT 1) FROM audit").fetchone(); return tuple(r)
def vs_anchor(s, anchor):
    c, mx, h = head(s)
    if c < anchor[0]: return "TRUNCATED (fewer rows than anchor)"
    row = s.db.execute("SELECT hash FROM audit WHERE id=?", (anchor[1],)).fetchone()
    return "anchor row matches" if row and row[0] == anchor[2] else "ANCHOR MISMATCH (history changed)"
def case(name, mutate):
    d, s = fresh()
    anchor = head(s)          # taken from THIS database before the attack
    mutate(s)
    print(f"{name:55s} audit_verify={s.audit_verify()!s:14s} anchor_check={vs_anchor(s, anchor)}")
d, s = fresh(); a0 = head(s)
print("baseline (no attack):", s.audit_verify(), "|", vs_anchor(s, a0))
print("anchor = (row count, last row id, head hash), recorded OUTSIDE the database. This check exists only in this experiment script, not in the repo.")

case("1 edit a middle row's detail, no rehash", lambda s: (s.db.execute("UPDATE audit SET detail_json='{\"i\": 99}' WHERE id=3"), s.db.commit()))
case("2 delete the last row", lambda s: (s.db.execute("DELETE FROM audit WHERE id=6"), s.db.commit()))
case("3 delete the last three rows", lambda s: (s.db.execute("DELETE FROM audit WHERE id>3"), s.db.commit()))
def edit_rehash(s):
    s.db.execute("UPDATE audit SET detail_json='{\"i\": 99}' WHERE id=3"); rehash(s.db, 3)
case("4 edit a middle row AND recompute the chain after it", edit_rehash)
def replace_all(s):
    s.db.execute("DELETE FROM audit")
    for i in range(6): s.audit("t", f"a{i}", {"i": i})   # re-created with fresh timestamps
case("5 rebuild the whole log (same events, new timestamps)", replace_all)
def truncate_then_append(s):
    s.db.execute("DELETE FROM audit WHERE id>4"); s.db.commit()
    for i in range(3): s.audit("t", "forged", {"i": i})
case("6 truncate to 4 rows then append 3 forged rows", truncate_then_append)
