"""Compute an offline table of points for the four documented NIST plots."""
import json
import math
import sys
from statistics import NormalDist

def panels(series, unit, width):
    if not isinstance(series,list) or len(series)<2 or not isinstance(unit,str) or not unit.strip():
        raise ValueError("Provide at least two measurements in acquisition order and their common unit.")
    if isinstance(width,bool) or not isinstance(width,(int,float)) or not math.isfinite(width) or width<=0:
        raise ValueError("Bin width must be positive and finite in the measurement unit.")
    if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in series):
        raise ValueError("All observations must be finite numeric values.")
    n=len(series);low=min(series)
    bin_count=max(1,math.ceil((max(series)-low)/width))
    if bin_count>max(1000,10*n):
        raise ValueError("This local demonstration limits bin count; choose a larger width.")
    counts=[0]*bin_count
    for v in series:
        index=min(math.floor((v-low)/width),bin_count-1)
        counts[index]+=1
    endpoint=0.5**(1/n);points=[]
    for i,v in enumerate(sorted(series),1):
        prob=1-endpoint if i==1 else endpoint if i==n else (i-.3175)/(n+.365)
        points.append([NormalDist().inv_cdf(prob),v])
    return dict(quantity_unit=unit,origin='caller observations',bin_width=width,
                run_sequence=[[i,v] for i,v in enumerate(series,1)],
                lag_one=[list(pair) for pair in zip(series,series[1:])],
                histogram=[dict(lower=low+i*width,upper=low+(i+1)*width,
                                closed_upper=i==bin_count-1,count=c,density=c/(n*width)) for i,c in enumerate(counts)],
                density_unit='1/('+unit+')',normal_probability=points,
                source_sections=['1.3.3.14','1.3.3.15','1.3.3.21','1.3.3.25','1.3.3.32'],
                decision_owner='Analyst reviews all panels and records separate findings for the four-plot protocol.')

if __name__=='__main__':
    try:
        a=json.load(sys.stdin);print(json.dumps(panels(a['measurements'],a['unit'],a['bin_width']),allow_nan=False,sort_keys=True))
    except (KeyError,ValueError,TypeError,OverflowError) as e:
        print(str(e),file=sys.stderr);sys.exit(2)
