"""Aggregate-only EHR timing audit and deterministic simulation (Python 3.10+)."""
import argparse, collections, csv, datetime as dt, gzip, hashlib, itertools, json
import math, pathlib, random, sqlite3, statistics
from bisect import bisect_left, bisect_right

CUTOFF = 1440
BASE = "https://physionet.org/files/mimic-iv-demo/2.2/hosp/"
SQL = """
CASE WHEN lo IS NOT NULL AND hi IS NOT NULL AND lo > hi THEN 'inconsistent'
     WHEN hi IS NOT NULL AND hi <= cutoff THEN 'on_time'
     WHEN lo IS NOT NULL AND lo > cutoff THEN 'late'
     ELSE 'uncertain' END
"""

def gate(lo, hi, cutoff):
    if lo is not None and hi is not None and lo > hi:
        return "inconsistent"
    if hi is not None and hi <= cutoff:
        return "on_time"
    if lo is not None and lo > cutoff:
        return "late"
    return "uncertain"

def asof(versions, policy, cutoff=CUTOFF):
    """Return latest eligible event version. Keys: event, revision, event_time."""
    eligible = (v for v in versions if v[2] <= cutoff and policy(v))
    return max(eligible, key=lambda v: (v[2], v[0], v[1]), default=None)

def conformance():
    conn = sqlite3.connect(":memory:")
    pairs = list(itertools.product((None,-2,-1,0,1,2), repeat=2))
    conn.execute("CREATE TABLE cases(id,lo,hi,cutoff)")
    conn.executemany("INSERT INTO cases VALUES(?,?,?,0)",
                     [(i, lo, hi) for i,(lo,hi) in enumerate(pairs)])
    independent_checks = 0
    for i, found in conn.execute(f"SELECT id,{SQL} FROM cases ORDER BY id"):
        lo, hi = pairs[i]
        assert found == gate(lo, hi, 0)
        possible = [t for t in range(-3,4) if (lo is None or lo <= t) and (hi is None or t <= hi)]
        expected = ("inconsistent" if not possible else "on_time" if max(possible) <= 0
                    else "late" if min(possible) > 0 else "uncertain")
        assert expected == found
        independent_checks += 1
    refinement = 0
    for (lo,hi),(l2,u2) in itertools.product(pairs, repeat=2):
        if (lo is not None and (l2 is None or l2 < lo)) or (hi is not None and (u2 is None or u2 > hi)):
            continue
        a,b = gate(lo,hi,0),gate(l2,u2,0)
        if a not in {"on_time","late"} or b == "inconsistent":
            continue
        assert a == b
        refinement += 1
    # New revision of the same observation must not leak its amended value.
    old = (1,1,50,80,90,90,90,2.0)
    revised = (1,2,50,120,140,140,140,11.0)
    future_event = (2,1,102,103,104,104,104,5.0)
    late_newer_event = (3,1,60,95,101,101,101,4.0)
    versions = [old, revised, future_event, late_newer_event]
    assert asof(versions, lambda v: True, 100) == late_newer_event
    assert asof(versions, lambda v: v[3] <= 100, 100) == late_newer_event
    assert asof(versions, lambda v: gate(v[5],v[6],100)=="on_time", 100) == old
    assert asof([old,revised], lambda v: True, 100) == revised
    assert asof([old,revised], lambda v: v[4] <= 100, 100) == old
    assert asof([future_event], lambda v: True, 100) is None
    assert asof([old,revised], lambda v: v[4] <= 140, 140) == revised
    return dict(grid_cases=independent_checks, refinement_cases=refinement, asof_assertions=7)

def auc(scores, labels):
    neg = sorted(s for s,y in zip(scores,labels) if not y)
    pos = [s for s,y in zip(scores,labels) if y]
    return sum((bisect_left(neg,s)+bisect_right(neg,s))/2 for s in pos)/(len(pos)*len(neg))

def synthetic():
    sites = {}
    # Site mechanics differ; outcome and test signal are linked through a latent variable.
    for i,(name,transfer_mean,missing) in enumerate((("fast",10,.05),("queued",80,.20),("backlog",200,.45))):
        rng = random.Random(20261210+i)
        summary = {p: {"late_selected": 0, "latest_selected": 0, "score": []}
                   for p in ("event_only","release_only","bounded_asof","oracle")}
        labels, bounds = [],collections.Counter()
        default_site = lambda: {"event_only": lambda v: True,
                                "release_only":lambda v: v[3] <= CUTOFF,
                                "bounded_asof":lambda v: gate(v[5],v[6],CUTOFF)=="on_time",
                                "oracle":lambda v: v[4] <= CUTOFF}
        policies = default_site()
        for j in range(2000):
            z = rng.gauss(0,1)
            y = rng.random() < 1/(1+math.exp(-(-.7+1.3*z)))
            labels.append(y)
            older = z+rng.gauss(0,1.55)
            new = z+rng.gauss(0,.40)
            event = rng.randint(1060, CUTOFF)
            release = event + math.ceil(rng.expovariate(1/(28+12*max(z,0))))
            arrival = release + math.ceil(rng.expovariate(1/transfer_mean))
            observed_upper = None if rng.random() < missing else arrival
            # A logged snapshot carries the same version, so it yields an upper bound.
            # For tractability here it records the first arrival minute when present.
            lo = arrival if observed_upper is not None else release
            event_two = (2,1,event,release,arrival,lo,observed_upper,new)
            records = [(1,1,600,605,610,610,610,older),event_two]
            state = gate(lo,observed_upper,CUTOFF)
            assert (state != "on_time" or arrival <= CUTOFF) and (state != "late" or arrival > CUTOFF)
            bounds[state] += 1
            for p, rule in policies.items():
                v = asof(records,rule)
                summary[p]["late_selected"] += v[4] > CUTOFF
                summary[p]["latest_selected"] += v[0] == 2
                summary[p]["score"].append(v[7])
        for data in summary.values():
            data["auroc"] = auc(data.pop("score"),labels)
        assert summary["event_only"]["latest_selected"] == len(labels)
        assert summary["oracle"]["latest_selected"] >= summary["bounded_asof"]["latest_selected"]
        assert summary["bounded_asof"]["latest_selected"] == bounds["on_time"]
        assert summary["oracle"]["late_selected"] == summary["bounded_asof"]["late_selected"] == 0
        sites[name] = dict(n=len(labels), positives=sum(labels), receipt_missing_probability=missing,
                           transfer_mean_minutes=transfer_mean, bounds=dict(bounds), policies=summary)
    return sites

def rows(path):
    with gzip.open(path,"rt",newline="",encoding="utf-8") as fp:
        yield from csv.DictReader(fp)

def stamp(s):
    return dt.datetime.fromisoformat(s) if s else None

def empirical(folder):
    p_adm,p_lab = (folder/f"{n}.csv.gz" for n in ("admissions","labevents"))
    admits = {}
    total_admissions = 0
    for row in rows(p_adm):
        total_admissions += 1
        a,b = stamp(row["admittime"]),stamp(row["dischtime"])
        if a is not None and b is not None and b-a>=dt.timedelta(days=1):
            key = (row["subject_id"],row["hadm_id"])
            if key in admits: raise ValueError("Nonunique admission key")
            admits[key] = a
    hours = (6,12,24)
    results = {h:dict(count=collections.Counter(),lags=[], encounters=set(),
                      subjects=set(), proxy_late_encounters=set(),buffer_late=collections.Counter()) for h in hours}
    total_labs, joined_labs, missing_charttime = 0,0,0
    for r in rows(p_lab):
        total_labs += 1
        key = (r["subject_id"],r["hadm_id"])
        admission = admits.get(key)
        if admission is None: continue
        joined_labs += 1
        event=stamp(r["charttime"])
        if event is None:
            missing_charttime += 1
            continue
        occur = (event-admission).total_seconds()/60
        if not 0<=occur<=1440: continue
        stored=stamp(r["storetime"])
        release = (stored-admission).total_seconds()/60 if stored is not None else None
        for h in hours:
            t=h*60
            if occur>t: continue
            x=results[h]
            x["encounters"].add(key)
            x["subjects"].add(key[0])
            c=x["count"]
            c["candidate_rows"]+=1
            if release is None:
                c["missing_storetime"]+=1
            elif release<occur:
                c["inconsistent"]+=1
            else:
                x["lags"].append(release-occur)
                c["valid_pair"]+=1
                state=gate(release,release,t)
                c[f"proxy_{state}"]+=1
                x["buffer_late"][0]+=release>t
                for lag in (15,60,240):
                    x["buffer_late"][lag]+=release+lag>t
                if state=="late":
                    x["proxy_late_encounters"].add(key)
    details = {}
    for h,x in results.items():
        c=x["count"]; n=c["candidate_rows"]
        assert n==c["missing_storetime"]+c["inconsistent"]+c["valid_pair"]
        assert c["valid_pair"]==c["proxy_late"]+c["proxy_on_time"]
        assert c["proxy_late"]==x["buffer_late"][0]
        assert all(x["buffer_late"][a]<=x["buffer_late"][b] for a,b in ((0,15),(15,60),(60,240)))
        assert len(x["lags"])==c["valid_pair"]
        details[h] = {**{k:c[k] for k in ("candidate_rows","missing_storetime","inconsistent","valid_pair","proxy_late","proxy_on_time")},
                      "encounters":len(x["encounters"]), "subjects":len(x["subjects"]),
                      "proxy_late_encounters":len(x["proxy_late_encounters"]),
                      "lag_median_minutes":statistics.median(x["lags"]),
                      "lag_p90_minutes":statistics.quantiles(x["lags"],n=10,method="inclusive")[8],
                      "assumed_fixed_lag_late":dict(x["buffer_late"])}
    return dict(total_admissions=total_admissions, eligible_admissions=len(admits),
                eligible_subjects=len({k[0] for k in admits}),total_lab_rows=total_labs,
                lab_rows_linked_to_eligible=joined_labs, missing_charttime_on_eligible=missing_charttime,
                results=details, sha256={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (p_adm,p_lab)})

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=pathlib.Path)
    p.add_argument("--output",type=pathlib.Path,required=True)
    args=p.parse_args()
    result={"conformance":conformance(),"synthetic":synthetic()}
    if args.input is not None: result["mimic_demo"]=empirical(args.input)
    args.output.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")

if __name__=="__main__":
    main()
