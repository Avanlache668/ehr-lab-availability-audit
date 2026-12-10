"""Independent SQLite aggregation: does not import or execute the Python audit."""
import argparse, csv, gzip, hashlib, json, sqlite3
from pathlib import Path
SQL = """
WITH admissions_24h AS (
    SELECT person, admission, unixepoch(started) AS anchor
    FROM admission_meta
    WHERE unixepoch(discharged)-unixepoch(started)>=86400
), events AS (
    SELECT a.person, a.admission, unixepoch(l.occurred) AS occurred,
           unixepoch(l.stored) AS storage, a.anchor+?*3600 AS cutoff
    FROM admissions_24h a
    JOIN lab_meta l ON a.person=l.person AND a.admission=l.admission
), windowed AS (
    SELECT * FROM events WHERE occurred BETWEEN cutoff-7200 AND cutoff
) SELECT count(*),
         sum(storage>=occurred),
         sum(storage IS NULL),
         sum(storage<occurred),
         sum(storage>=occurred AND storage>cutoff),
         sum(storage>=occurred AND storage<=cutoff),
         count(DISTINCT admission),
         count(DISTINCT person),
         count(DISTINCT CASE WHEN storage>=occurred AND storage>cutoff THEN admission END)
  FROM windowed
"""

def load(path, columns):
    with gzip.open(path,'rt',newline='',encoding='utf-8') as f:
        for r in csv.DictReader(f):
            yield tuple(r[k] if r[k] else None for k in columns)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("report",type=Path)
    p.add_argument("--baseline",type=Path)
    a=p.parse_args()
    d=json.loads(a.report.read_text())
    if a.baseline:
        b=json.loads(a.baseline.read_text())["mimic_demo"]
        assert b["sha256"]==d["sha256"], "Input versions differ"
        assert (b["eligible_admissions"],b["eligible_subjects"])==(d["eligible_admissions"],d["eligible_patients"])
        assert (b["results"]["24"]["proxy_late"],b["results"]["24"]["valid_pair"])==(488,15346)
        for h,x in d["results"].items():
            y=b["results"][h]
            assert x["valid_pairs"]<=y["valid_pair"] and x["stored_after_cutoff"]<=y["proxy_late"]
    q=sqlite3.connect(":memory:")
    q.executescript("CREATE TABLE admission_meta(person,admission,started,discharged,PRIMARY KEY(person,admission)); CREATE TABLE lab_meta(person,admission,occurred,stored);")
    for n,x in (("admission_meta","admissions"),("lab_meta","labevents")):
        cols=("admittime","dischtime") if x=="admissions" else ("charttime","storetime")
        f=a.folder/f"{x}.csv.gz"
        assert hashlib.sha256(f.read_bytes()).hexdigest()==d["sha256"][f.name]
        q.executemany(f"INSERT INTO {n} VALUES(?,?,?,?)",load(f,("subject_id","hadm_id")+cols))
    fields=("candidate_rows","valid_pairs","missing_storetime","storetime_before_charttime",
            "stored_after_cutoff","stored_at_or_before_cutoff","admissions_with_candidates",
            "patients_with_candidates","admissions_with_late_rows")
    n=0
    for h in (6,12,24):
        x=d["results"][str(h)]
        got=q.execute(SQL,(h,)).fetchone()
        want=tuple(x[k] for k in fields)
        assert got==want, (h,got,want)
        n+=len(want)
    print(f"Matched {n} aggregate counts across the three equal windows.")
    if a.baseline: print("Input hashes and 24 h baseline (488/15,346) unchanged.")
if __name__=="__main__": main()
