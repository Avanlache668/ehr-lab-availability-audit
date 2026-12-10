"""Aggregate sensitivity check; Python 3.9+, MIMIC-IV Demo v2.2 only."""
import argparse
import collections as c
import csv
from datetime import datetime
import gzip
import hashlib
import json
from pathlib import Path

HOURS = (6, 12, 24)
WIDTH_SECONDS = 7200
TIME = datetime.fromisoformat
FIELDS = ("candidate_rows", "valid_pairs", "missing_storetime", "storetime_before_charttime",
          "stored_after_cutoff", "stored_at_or_before_cutoff")

def rows(p):
    with gzip.open(p, "rt", newline="", encoding="utf-8") as f:
        yield from csv.DictReader(f)

def elapsed(s, start):
    return (TIME(s) - start).total_seconds()

def in_window(offset, cutoff):
    return cutoff-WIDTH_SECONDS <= offset <= cutoff

def classify(store_offset, event_offset, cutoff):
    if store_offset is None: return "missing"
    if store_offset < event_offset: return "inverted"
    return "late" if store_offset > cutoff else "on_time"

def edge_tests():
    cutoff = 6 * 3600
    assert not in_window(cutoff-7201, cutoff)
    assert in_window(cutoff-7200, cutoff)
    assert in_window(cutoff, cutoff)
    assert not in_window(cutoff+1, cutoff)
    assert classify(cutoff, cutoff, cutoff) == "on_time"
    assert classify(cutoff+1, cutoff, cutoff) == "late"
    assert classify(None, cutoff, cutoff) == "missing"
    assert classify(cutoff-1, cutoff, cutoff) == "inverted"
    return 8

def compute(folder):
    pa, pl = [folder / f"{x}.csv.gz" for x in ("admissions", "labevents")]
    starts = {}
    for x in rows(pa):
        a, b = x["admittime"], x["dischtime"]
        if a and b and (TIME(b)-TIME(a)).total_seconds()>=24*3600:
            k=(x["subject_id"],x["hadm_id"])
            assert k not in starts
            starts[k]=TIME(a)
    counts={h:c.Counter() for h in HOURS}
    adm={h:set() for h in HOURS}
    afe={h:set() for h in HOURS}
    shared_meta={h:set() for h in HOURS}
    for x in rows(pl):
        k=(x["subject_id"],x["hadm_id"])
        if k not in starts or not x["charttime"]:
            continue
        v=elapsed(x["charttime"], starts[k])
        for h in HOURS:
            cut=h*3600
            if not in_window(v,cut): continue
            counts[h]["candidate_rows"]+=1; adm[h].add(k); shared_meta[h].add(k[0])
            s=elapsed(x["storetime"], starts[k]) if x["storetime"] else None
            state=classify(s,v,cut)
            if state=="missing": counts[h]["missing_storetime"]+=1
            elif state=="inverted": counts[h]["storetime_before_charttime"]+=1
            else:
                counts[h]["valid_pairs"]+=1
                if state=="late":
                    counts[h]["stored_after_cutoff"]+=1
                    afe[h].add(k)
                else:
                    counts[h]["stored_at_or_before_cutoff"]+=1
    results={}
    for h in HOURS:
        x = {f:counts[h][f] for f in FIELDS}
        assert x["candidate_rows"]==x["valid_pairs"]+x["missing_storetime"]+x["storetime_before_charttime"]
        assert x["valid_pairs"]==x["stored_after_cutoff"]+x["stored_at_or_before_cutoff"]
        assert x["valid_pairs"]
        results[h]=dict(**x, admissions_with_candidates=len(adm[h]), patients_with_candidates=len(shared_meta[h]),
                        admissions_with_late_rows=len(afe[h]),
                        late_fraction_valid=x["stored_after_cutoff"]/x["valid_pairs"])
    return dict(source="MIMIC-IV Clinical Database Demo v2.2", eligible_admissions=len(starts),
                eligible_patients=len({k[0] for k in starts}), window_seconds=WIDTH_SECONDS,
                boundaries="closed on both ends; late if storetime > cutoff",
                sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (pa,pl)},
                synthetic_edge_tests=edge_tests(), results=results)

if __name__=="__main__":
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--input", required=True, type=Path)
    a.add_argument("--output", required=True, type=Path)
    v=a.parse_args()
    v.output.write_text(json.dumps(compute(v.input),sort_keys=True,indent=2)+"\n")
