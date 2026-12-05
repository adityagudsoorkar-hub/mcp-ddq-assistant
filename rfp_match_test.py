import json, math, ollama
lib = json.load(open("rfp_library.json"))["entries"]
E = lambda t: ollama.embeddings(model="nomic-embed-text", prompt=t)["embedding"]
def cos(a,b): return sum(x*y for x,y in zip(a,b))/math.sqrt(sum(x*x for x in a)*sum(y*y for y in b))
tests = [
 ("What steps do you take to ensure there is enough cash to pay pensions when markets fall?", "OCIO-07"),
 ("Please explain your criteria for hiring third-party asset managers.", "OCIO-09"),
 ("When would you replace one of the underlying managers?", "OCIO-10"),
 ("Is your organization a signatory to PRI, and how do you consider sustainability?", "OCIO-11"),
 ("Who votes the shares held in our portfolio?", "OCIO-12"),
 ("Explain how you get paid and whether you receive revenue from managers.", "OCIO-13"),
 ("Is the firm independently owned?", "OCIO-03"),
 ("How much money do you oversee for outsourced clients?", "OCIO-02"),
 ("Can we cancel the mandate, and with how much notice?", "OCIO-18"),
 ("Are your returns verified against an industry standard?", "OCIO-16"),
 ("How do you protect against ransomware and data breaches?", "OCIO-19"),
 ("Will you act as a fiduciary for our plan?", "OCIO-17"),
]
negatives = ["What is your policy on holding cryptocurrency?", "Do you offer defined contribution recordkeeping?", "Describe your diversity, equity and inclusion statistics."]
strategies = {
 "A: whole Q&A block": {e["id"]: [E(e["question"]+"\n"+e["answer"])] for e in lib},
 "B: answer only": {e["id"]: [E(e["answer"])] for e in lib},
 "C: questions (main + alternates)": {e["id"]: [E(q) for q in [e["question"]]+e["alt_questions"]] for e in lib},
}
for name, idx in strategies.items():
    top1=0; margins=[]; truescores=[]
    for q, want in tests:
        qv=E(q); sc=sorted(((max(cos(qv,v) for v in vs),i) for i,vs in idx.items()), reverse=True)
        top1 += sc[0][1]==want
        ts=dict((i,s) for s,i in sc)[want]; truescores.append(ts)
        best_other=max(s for s,i in sc if i!=want); margins.append(ts-best_other)
    neg=[max(max(cos(E(q),v) for v in vs) for vs in idx.values()) for q in negatives]
    print(f"{name:34} top1 {top1}/{len(tests)}  right-answer score min {min(truescores):.2f} avg {sum(truescores)/len(truescores):.2f}  avg margin {sum(margins)/len(margins):+.3f}  off-topic best {max(neg):.2f} (min {min(neg):.2f})")
print("--- detail")
strategies["D: questions + answer, best of"] = {e["id"]: [E(q) for q in [e["question"]]+e["alt_questions"]]+[E(e["answer"])] for e in lib}
for name, idx in strategies.items():
    miss=[]
    top1=0; margins=[]
    for q, want in tests:
        qv=E(q); sc=sorted(((max(cos(qv,v) for v in vs),i) for i,vs in idx.items()), reverse=True)
        if sc[0][1]!=want: miss.append((q[:45],want,sc[0][1],round(sc[0][0],3)))
        else: top1+=1
        s=dict((i,s) for s,i in sc); margins.append(s[want]-max(v for k,v in s.items() if k!=want))
        top3 = want in [i for _,i in sc[:3]]
    print(name, top1, f"{sum(margins)/len(margins):+.3f}", miss)
print("--- D summary")
idx=strategies["D: questions + answer, best of"]
ts=[];top3=0
for q,want in tests:
    qv=E(q); s={i:max(cos(qv,v) for v in vs) for i,vs in idx.items()}; ts.append(s[want])
print("right min %.2f avg %.2f" % (min(ts), sum(ts)/len(ts)))
for q in negatives:
    qv=E(q); s=sorted(((max(cos(qv,v) for v in vs),i) for i,vs in idx.items()),reverse=True)[0]; print(q[:40], round(s[0],2), s[1])
