"""Fill empty roadside stretches with generated Filipino street buildings (shophouses, sari-sari stores, small apartments)."""
import json,random,sys,os
def fill(path):
    d=json.load(open(path));L=d['L'];rnd=random.Random(os.path.basename(path))
    avoid=[(s-14,s+14) for s,_ in d.get('exits',[])]+[(b-50,b+50) for b in d.get('bridges',[]) if isinstance(b,(int,float))]+[(0,30),(L-30,L)]
    def blocked(a,b):return any(a<y and b>x for x,y in avoid)
    added=0;before=len(d['b'])
    for side in (1,-1):
        occ=[]
        for k,h,n,f in d['b']:
            xs,ss=f[0::2],f[1::2]
            if side>0 and min(xs)<45 and sum(xs)>0: occ.append((min(ss),max(ss)))
            if side<0 and max(xs)>-65 and sum(xs)<0: occ.append((min(ss),max(ss)))
        occ.sort();free=[];cur=0
        for a,b in occ:
            if a>cur+22:free.append((cur+2,a-2))
            cur=max(cur,b)
        if L>cur+22:free.append((cur+2,L-2))
        for a,b in free:
            s=a
            while s<b-6:
                w=rnd.uniform(7,15);w=min(w,b-s)
                if w<6:break
                if rnd.random()<.12 or blocked(s,s+w):s+=w+rnd.uniform(3,9);continue
                dep=rnd.uniform(8,15);r=rnd.random()
                kind,h=(('condo',rnd.uniform(14,24)) if r<.08 else ('old',rnd.choice([6,7,8,9,10])) if r<.55 else ('pink',rnd.choice([6,7,8])) if r<.78 else ('mint',rnd.choice([6,7,8,9])))
                x0=12.5+rnd.uniform(0,1.5) if side>0 else -34-rnd.uniform(0,1.5)
                x1=x0+dep if side>0 else x0-dep
                f=[round(x0,1),round(s,1),round(x0,1),round(s+w,1),round(x1,1),round(s+w,1),round(x1,1),round(s,1)]
                d['b'].append([kind,round(h,1),'',f]);added+=1
                s+=w+rnd.uniform(.3,2.5)
    json.dump(d,open(path,'w'),separators=(',',':'))
    print(os.path.basename(path),'buildings',before,'->',len(d['b']),'(+%d)'%added,'per km',round(len(d['b'])/(L/1000)))
for p in sys.argv[1:]:fill(p)
