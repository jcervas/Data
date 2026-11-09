import sys, collections
base=sys.argv[1]
cty={}; city={}
for ln in open(base+'/county.txt',encoding='latin-1'):
    p=ln.rstrip('\n').split('\t')
    if len(p)>=2: cty[p[0].strip()]=p[1].strip()
for ln in open(base+'/2024city.txt',encoding='latin-1'):
    p=ln.rstrip('\n').split('\t')
    if len(p)>=5: city[(p[2].strip(),p[3].strip())]=p[4].strip()
def key(ct,w,pn,lbl):
    s=ct
    if w and w!='0': s+=f", Ward {int(w)}"
    s+=f", Precinct {pn}{lbl}"
    return s
tup=collections.defaultdict(set); strs=collections.defaultdict(set)
odd=set()
for ln in open(base+'/2024vote.txt',encoding='latin-1'):
    p=ln.rstrip('\n').split('\t')
    if len(p)<12 or p[2].strip()!='6': continue
    cc,tc,w,pn,lbl=p[6].strip(),p[7].strip(),p[8].strip(),p[9].strip(),p[10].strip()
    cn=cty.get(cc,'??'); ct=city.get((cc,tc),'??CITY'+tc)
    if ct.startswith('{') or ct=='??CITY'+tc: odd.add((cn,ct))
    tup[cn].add((ct,w,pn,lbl)); strs[cn].add(key(ct,w,pn,lbl))
t=sum(len(v) for v in tup.values()); s=sum(len(v) for v in strs.values())
print("tuples",t,"strings",s,"collisions",t-s)
for cn in tup:
    if len(tup[cn])!=len(strs[cn]): print("COLLIDE",cn,len(tup[cn]),len(strs[cn]))
print("non-place units:",sorted(odd))
print("counties with house rows:",len(tup))
import itertools
print("sample keys:", sorted(strs['WAYNE'])[:6] if 'WAYNE' in strs else list(strs.items())[0][1].__iter__().__next__())
print("AVCB-ish keys sample:", [k for v in strs.values() for k in v if 'CB' in k][:6])
