"""Used by the other scripts: write networks, the app's own answers, and the questions asked, in a form the Lean checker reads.
Numbers go out as typed (decimal fractions); the app's answers go out as the exact value of the computer number."""
import sys
from fractions import Fraction as Fr
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))    # the repository, for the dwm package
from dwm.core import definitions as D, gaps as G

dec=lambda x:Fr(repr(float(x)))
f=lambda x:f'{x.numerator}/{x.denominator}' if x.denominator!=1 else str(x.numerator)
L=lambda l:','.join(map(f,l)) or '-'
def node_line(net,n,pos):
    ps=','.join(f'{pos[p]}:{net.nodes[p].n}' for p in n.parents) or '-'
    if n.def_type=='table': return f"N {n.n} T {ps} {L(dec(v) for v in np.asarray(n.table).reshape(-1))}"
    if n.def_type=='effects':
        fac=[]
        for pid in n.parents:
            p=net.nodes[pid]; ref=D.effects_ref_index(net,n,pid); fs=(n.effects.get('factors',{}).get(pid) or {}); row=[]
            for i,s in enumerate(p.states):
                v=fs.get(s.name) if i!=ref else None
                v=(v.get('v') if isinstance(v,dict) else v) if v is not None else None
                v=[None] if v is None else list(np.atleast_1d(np.array(v,dtype=object)))
                if len(v)==1: v=v*(n.n-1)
                row+=[Fr(1) if q is None else dec(q) for q in v]
            fac.append(L(row))
        b=[dec(v) for v in n.effects['baseline']]; t=sum(b); b=[v/t for v in b]
        return ' '.join([f"N {n.n} {'R' if n.effects.get('scale','odds')=='risk' else 'O'} {ps} {L(b)}"]+fac)
    if n.def_type=='noisy':
        leak=[dec(v) for v in n.noisy['leak']]; t=sum(leak); fac=[]
        for pid in n.parents:
            row=[]
            for s in net.nodes[pid].states:
                v=[dec(q) for q in D.noisy_strength(net,n,pid,s.name)]; u=sum(v); row+=[q/u for q in v]
            fac.append(L(row))
        return ' '.join([f"N {n.n} X {ps} {L([v/t for v in leak])}"]+fac)
def write(net,name,queries,out,cap=1<<18):
    """queries: [(evidence {id: state index}, node id)]. The app is asked first; what it calls not known is skipped."""
    k=0; skipped={'not known':0,'equation':0,'big':0}
    for ev,q in queries:
        e={i:{'kind':'hard','state':net.nodes[i].states[s].name} for i,s in ev.items()}
        res=net.engine().infer(e); ans=res.marginals[q]
        if 'impossible' in (res.error or ''): ans=np.array([])   # refused: the checker must find a chance of exactly 0
        if np.isnan(ans).any(): skipped['not known']+=1; continue
        full={**e,**G.assumed(net,e)}
        keep=set(full)|{q}; keep|=net.ancestors(keep); order=[i for i in net.topological_order() if i in keep]
        if any(net.nodes[i].def_type=='expression' for i in order): skipped['equation']+=1; continue
        # parts of the network that do not connect to the question are left out (each sums to 1)
        comp={q}; grew=True
        if not len(ans): comp=set(order)       # a refused finding may sit in a part that does not touch the question
        while grew:
            grew=False
            for i in order:
                for p in net.nodes[i].parents:
                    if (i in comp)!=(p in comp): comp|={i,p}; grew=True
        order=[i for i in order if i in comp]
        size=1
        for i in order: size*= 1 if i in full else net.nodes[i].n
        if size>cap: skipped['big']+=1; continue
        pos={i:j for j,i in enumerate(order)}
        out.write(f"NET {name}\n"+''.join(node_line(net,net.nodes[i],pos)+'\n' for i in order))
        es=','.join(f"{pos[i]}:{net.nodes[i].state_index(x['state'])}" for i,x in full.items() if i in pos) or '-'
        out.write(f"Q {pos[q]} {es} {L([Fr(float(v)) for v in ans])}\n"); k+=1
    return k,skipped
