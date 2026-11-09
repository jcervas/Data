import sys, collections
base = sys.argv[1]
cty = {}
for ln in open(base+'/county.txt', encoding='latin-1'):
    p = ln.rstrip('\n').split('\t')
    if len(p)>=2: cty[p[0].strip()] = p[1].strip()
city = {}
for ln in open(base+'/2024city.txt', encoding='latin-1'):
    p = ln.rstrip('\n').split('\t')
    if len(p)>=5: city[(p[2].strip(),p[3].strip())] = p[4].strip()
names={}
for ln in open(base+'/2024name.txt', encoding='latin-1'):
    p=ln.rstrip('\n').split('\t')
    if len(p)>=10 and p[2].strip()=='6':
        names[(p[3].strip(),p[4].strip(),p[5].strip())]=(p[6].strip(),p[7].strip(),p[8].strip(),p[9].strip())
print("counties:",len(cty),"cities:",len(city),"house candidates:",len(names))
print("sample city:",list(city.items())[:3])
print("sample cand:",list(names.items())[:4])
dist=collections.Counter(); keys=collections.defaultdict(set); rows=0
avcb=collections.Counter(); samples=[]
for ln in open(base+'/2024vote.txt', encoding='latin-1'):
    p=ln.rstrip('\n').split('\t')
    if len(p)<12 or p[2].strip()!='6': continue
    rows+=1
    dc=p[3].strip(); cc=p[6].strip(); tc=p[7].strip(); ward=p[8].strip(); pn=p[9].strip(); lbl=p[10].strip(); v=p[11].strip()
    dist[dc]+=int(v or 0)
    cn=cty.get(cc,'?'); ct=city.get((cc,tc),'?')
    key=(cn, ct, ward, pn, lbl)
    keys[cn].add((ct,ward,pn,lbl))
    if int(pn or 0)>=900 or lbl.upper().startswith('AVCB'): avcb[lbl]+=1
    if len(samples)<8: samples.append(p[:12])
print("house rows:",rows)
print("districts:",sorted(dist.items()))
print("distinct (county,city,ward,prec,label):",sum(len(v) for v in keys.values()))
print("AVCB labels:",avcb.most_common(10))
for s in samples: print(s)
# ward usage
wards=collections.Counter()
labels=collections.Counter()
for cn,v in keys.items():
    for ct,w,pn,lbl in v:
        wards[w]+=1; labels[lbl]+=1
print("ward values top:",wards.most_common(8))
print("label values top:",labels.most_common(12))
