"""Independent SQL replication of MIMIC-IV Demo counts; prints no individual records."""
import argparse, csv, gzip, json, pathlib, sqlite3

def load(conn, folder, t, fields, named):
    with gzip.open(folder / (named + ".csv.gz"), "rt", newline="") as f:
        conn.executemany(f"INSERT INTO {t} VALUES({','.join('?' for _ in fields)})",
                         (tuple(r[k] or None for k in fields) for r in csv.DictReader(f)))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=pathlib.Path)
    p.add_argument("report",type=pathlib.Path)
    a=p.parse_args()
    d=json.loads(a.report.read_text())['mimic_demo']['results']
    conn=sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE adm(p TEXT,e TEXT,adm TEXT,dis TEXT, PRIMARY KEY(p,e))")
    conn.execute("CREATE TABLE lab(p TEXT,e TEXT,event TEXT,stored TEXT)")
    load(conn,a.input,"adm",("subject_id","hadm_id","admittime","dischtime"),"admissions")
    load(conn,a.input,"lab",("subject_id","hadm_id","charttime","storetime"),"labevents")
    keys=("candidate_rows","valid_pair","missing_storetime","inconsistent","proxy_late","proxy_on_time","encounters","subjects","proxy_late_encounters")
    n=0
    for h in (6,12,24):
        sql="""
        WITH joined AS (
          SELECT l.*, unixepoch(a.adm)+?*3600 AS cut
          FROM lab l JOIN adm a ON a.p=l.p AND a.e=l.e
          WHERE unixepoch(a.dis)-unixepoch(a.adm)>=86400
            AND unixepoch(l.event) BETWEEN unixepoch(a.adm) AND unixepoch(a.adm)+?*3600
        ) SELECT count(*),sum(stored>=event),sum(stored IS NULL),sum(stored<event),
            sum(stored>=event AND unixepoch(stored)>cut),
            sum(stored>=event AND unixepoch(stored)<=cut),
            count(DISTINCT e), count(DISTINCT p),
            count(DISTINCT CASE WHEN stored>=event AND unixepoch(stored)>cut THEN e END),
            sum(stored>=event AND unixepoch(stored)+900>cut),
            sum(stored>=event AND unixepoch(stored)+3600>cut),
            sum(stored>=event AND unixepoch(stored)+14400>cut)
        FROM joined
        """
        x=d[str(h)]
        expected=tuple(x[k] for k in keys)+tuple(x["assumed_fixed_lag_late"][i] for i in ("15","60","240"))
        got=conn.execute(sql,(h,h)).fetchone()
        assert got==expected,(h,got,expected)
        n+=len(expected)
    print(f"Independent SQL matches {n} aggregate counts across 6, 12 and 24 hours.")
if __name__=="__main__":
    main()
