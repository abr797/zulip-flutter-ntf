"""Diagnostic-only comparisons on real 4 kHz output bursts; never a PASS gate.

#26 observed all good real delivery/quiet controls but failed raw intra-tone
correlation. Test bounded global sample-clock scaling and phase-insensitive
whole time-frequency shape separately; preserve the original acceptance.
No raw samples, tone names, URIs or captured audio emitted or stored.
"""
import math
from itertools import combinations
from emulator_audio import similarity

# ±4% clock/stretch hypotheses, 0.5% grid; same ±40 ms lag as original.
RATIOS=tuple(i/200 for i in range(192,209))
HOP=40
WINDOW=80
COEFF=tuple((tuple(math.cos(2*math.pi*k*i/WINDOW)*(.5-.5*math.cos(2*math.pi*i/(WINDOW-1))) for i in range(WINDOW)),
             tuple(math.sin(2*math.pi*k*i/WINDOW)*(.5-.5*math.cos(2*math.pi*i/(WINDOW-1))) for i in range(WINDOW)))
            for k in range(1,WINDOW//2))


def valid(data):
    if not 80<=len(data)<=32000 or not all(math.isfinite(x) for x in data) or not any(data):
        raise RuntimeError('Invalid diagnostic burst')


def resample(data,ratio):
    # Duration scaling only, bounded in scaled_similarity; whole signal
    # energy retained in normalization rather than cropping a good subpart.
    if not data or not .96<=ratio<=1.04:
        raise RuntimeError('Invalid bounded clock model')
    out=[]
    for i in range(round(len(data)*ratio)):
        pos=min(i/ratio,len(data)-1)
        idx=int(pos)
        fraction=pos-idx
        out.append(data[idx]*(1-fraction)+data[min(idx+1,len(data)-1)]*fraction)
    return tuple(out)


def best_lag(a,b,radius):
    norm=math.sqrt(sum(x*x for x in a)*sum(y*y for y in b))
    if norm<=0:raise RuntimeError('No diagnostic energy')
    best=(-1,0)
    for lag in range(-radius,radius+1):
        aa,bb=(a[-lag:],b) if lag<0 else (a,b[lag:])
        score=abs(sum(x*y for x,y in zip(aa,bb)))/norm
        if score>best[0]:best=(min(1.0,score),lag)
    return best


def scaled_similarity(a,b):
    valid(a);valid(b)
    scores=[]
    for ratio in RATIOS:
        score,lag=best_lag(resample(a,ratio),b,160)
        scores.append((score,ratio,lag))
    # Stable deterministic tie-break near unity and zero lag.
    return max(scores,key=lambda r:(r[0],-abs(r[1]-1),-abs(r[2])))


def local_lags(a,b,ratio,lag):
    # Diagnostic only: best residual delay in three fixed equal segments
    # after global scale/lag, to expose nonuniform clock/phase variation.
    # This never substitutes local segment matches for whole-burst acceptance.
    a=resample(a,ratio)
    a,b=(a[-lag:],b) if lag<0 else (a,b[lag:])
    overlap=min(len(a),len(b))
    result=[]
    for i in range(3):
        start,end=overlap*i//3,overlap*(i+1)//3
        aa,bb=a[start:end],b[start:end]
        if len(aa)<40 or not any(aa) or not any(bb):
            result.append(None)
            continue
        score,offset=best_lag(aa,bb,40)
        result.append({'score':round(score,3),'residual_lag_samples':offset})
    return result


def spectrum(data):
    valid(data)
    # Full 20ms Hann spectra every 10ms, with start/end padding. Magnitudes
    # discard sample phase but preserve temporal order and relative energy.
    padded=(0.0,)*(WINDOW//2)+tuple(data)+(0.0,)*WINDOW
    result=[]
    for start in range(0,len(data)+WINDOW//2,HOP):
        frame=padded[start:start+WINDOW]
        result.append(tuple(math.hypot(sum(x*c for x,c in zip(frame,real)),
                                       sum(x*c for x,c in zip(frame,imag)))
                            for real,imag in COEFF))
    return tuple(result)


def spectral_pair(a,b):
    # Align whole ordered frames over the same bounded clock and time shift.
    # No per-frame matching or crop; this cannot ignore unmatched tail energy.
    bins=len(a[0])
    right=tuple(x for frame in b for x in frame)
    scores=[]
    for ratio in RATIOS:
        frames=[]
        for i in range(round(len(a)*ratio)):
            pos=min(i/ratio,len(a)-1);idx=int(pos);frac=pos-idx
            frames.extend(x*(1-frac)+y*frac for x,y in zip(a[idx],a[min(idx+1,len(a)-1)]))
        norm=math.sqrt(sum(x*x for x in frames)*sum(x*x for x in right))
        if norm<=0:raise RuntimeError('No spectral energy')
        for lag in range(-4,5):
            n=lag*bins
            aa,bb=(frames[-n:],right) if n<0 else (frames,right[n:])
            score=min(1.,sum(x*y for x,y in zip(aa,bb))/norm)
            scores.append((score,ratio,lag))
    return max(scores,key=lambda r:(r[0],-abs(r[1]-1),-abs(r[2])))


def spectral_similarity(a,b):
    return spectral_pair(spectrum(a),spectrum(b))


def compare_groups(groups):
    if set(groups)!={'ordinary','a','b'} or any(len(v)!=2 for v in groups.values()):
        raise RuntimeError('Expected exactly two actual bursts per group')
    captures={(name,i):wave for name in sorted(groups) for i,wave in enumerate(groups[name],1)}
    spectra={key:spectrum(wave) for key,wave in captures.items()}
    result=[]
    for left,right in combinations(captures,2):
        a,b=captures[left],captures[right]
        wave,ratio,lag=scaled_similarity(a,b)
        spectral,sratio,slag=spectral_pair(spectra[left],spectra[right])
        result.append({'pair':f'{left[0]}/{right[0]}','repeats':[left[1],right[1]],
                       'samples':[len(a),len(b)],'raw':round(similarity(a,b),3),
                       'scaled':round(wave,3),'scale':ratio,'lag_samples':lag,
                       'spectral':round(spectral,3),'spectral_scale':sratio,'spectral_lag_frames':slag,
                       'local_lags':local_lags(a,b,ratio,lag) if left[0]==right[0] else None})
    return result
