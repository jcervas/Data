import sys, collections, csv, re
f=sys.argv[1]
lines=open(f, encoding='latin-1').read().split('\n')
hdr=lines[1].split('\t'); idx={h:i for i,h in enumerate(hdr)}
dist=collections.Counter(); bycand=collections.defaultdict(int); counties=collections.defaultdict(set)
dc=collections.Counter()
for ln in lines[2:]:
    if not ln.strip(): continue
    p=ln.split('\t')
    if len(p)<len(hdr): continue
    od=p[idx['OfficeDescription']].strip()
    if 'REPRESENTATIVE IN CONGRESS' not in od: continue
    m=re.match(r'^(\d+)(?:ST|ND|RD|TH) DISTRICT ', od)
    d=int(m.group(1)) if m else None
    dc[p[idx['DistrictCode(Text)']].strip()]+=1
    v=int(p[idx['CandidateVotes']] or 0)
    dist[d]+=v
    bycand[(d,p[idx['CandidateLastName']].strip(),p[idx['CandidateFirstName']].strip(),p[idx['PartyDescription']].strip(),p[idx['WriteIn(W)/Uncommitted(Z)']].strip())]+=v
    counties[d].add(p[idx['CountyName']].strip())
print("raw DistrictCode values:", dc.most_common())
print(f"{'CD':>3} {'SoS county-file total':>22} {'counties':>9}")
tot=0
for d in sorted(dist, key=lambda x:(x is None, x)):
    print(f"{str(d):>3} {dist[d]:>22,} {len(counties[d]):>9}"); tot+=dist[d]
print("ALL:", f"{tot:,}")
with open('/tmp/mi_house_district_totals.csv','w',newline='') as out:
    w=csv.writer(out); w.writerow(['district','candidate_last','candidate_first','party','writein','votes'])
    for k,v in sorted(bycand.items(), key=lambda x:(x[0][0],-x[1])): w.writerow(list(k)+[v])
