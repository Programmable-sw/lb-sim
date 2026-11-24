import base as b
import json,shutil
P=b.P
old=P.parent/'dcqcn-keep95-slower-decrease-20261123'
for name in ('htsim_pretrim','BUILD_IDENTITY.json'):
 if not(P/name).exists():shutil.copy2(old/name,P/name)
# Target recovery acceleration and HA-stage overshoot separately; preserve current ECN.
b.PROFILES={
 'K95_T40_D4_A10_H20':dict(keep=95,T=40,dec=4,ai=.010,hai=.020,cnp=1),
 'K95_T30_D4_A10_H20':dict(keep=95,T=30,dec=4,ai=.010,hai=.020,cnp=1),
 'K95_T30_D8_A10_H20':dict(keep=95,T=30,dec=8,ai=.010,hai=.020,cnp=1),
 'K95_T40_D8_A10_H30':dict(keep=95,T=40,dec=8,ai=.010,hai=.030,cnp=1),
 'K90_T40_D4_A10_H30':dict(keep=90,T=40,dec=4,ai=.010,hai=.030,cnp=1),
 'K90_T30_D4_A10_H20':dict(keep=90,T=30,dec=4,ai=.010,hai=.020,cnp=1),
 'K98_T40_D4_A10_H20':dict(keep=98,T=40,dec=4,ai=.010,hai=.020,cnp=1),
 'K95_T30_D4_A20_H20':dict(keep=95,T=30,dec=4,ai=.020,hai=.020,cnp=1)}
(P/'PROFILES.json').write_text(json.dumps(b.PROFILES,indent=2))
specs=[b.make('screen',k)for k in b.PROFILES]
b.batch(specs)
chosen=[s['profile']for s in sorted(specs,key=b.rank)[:2]]
(P/'SHORTLIST.json').write_text(json.dumps(chosen))
val=[b.make('validate',k,s,q,seed,100100 if q==1 else 50100)for k in chosen for s,q in [(4,1),(2,10),(4,10)]for seed in (41,42)]
(P/'CASES.json').write_text(json.dumps(specs+val,indent=2));b.batch(val)
print('COMPLETE',chosen,flush=True)
