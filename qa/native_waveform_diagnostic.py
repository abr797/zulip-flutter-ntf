"""48 kHz monitor PCM diagnostics, never an acceptance gate.

Same bounded lag and complete-burst energy as the original 4 kHz measure.
No sound payloads leave disposable process memory; only numerical metrics.
"""
import cmath
import math
from itertools import combinations
from functools import lru_cache

from emulator_audio import RATE, FRAME, decimate_tone
from waveform_diagnostic import spectrum as decimated_spectrum

NFFT=1024
HOP=480
LOW_BINS=math.ceil(2000*NFFT/RATE)-1
RADIUS=RATE*40//1000
WINDOW=tuple(.5-.5*math.cos(2*math.pi*i/(NFFT-1)) for i in range(NFFT))


def validate(data):
    if not 4*FRAME<=len(data)<=8*RATE or not any(data):
        raise RuntimeError('Invalid native diagnostic burst')


@lru_cache(maxsize=24)
def twiddles(size, inverse):
    sign=1 if inverse else -1
    return tuple(cmath.exp(sign*2j*math.pi*k/size) for k in range(size//2))


def fft(data, inverse=False):
    """Radix-2 FFT: stdlib only, deterministic, no signal-processing dependency."""
    n=len(data)
    if n==0 or n&(n-1):
        raise ValueError('FFT requires power-of-two length')
    out=list(data)
    j=0
    for i in range(1,n):
        bit=n>>1
        while j&bit:
            j^=bit;bit>>=1
        j^=bit
        if i<j:out[i],out[j]=out[j],out[i]
    size=2
    while size<=n:
        half=size//2;weights=twiddles(size,inverse)
        for start in range(0,n,size):
            for k,w in enumerate(weights):
                i=start+k;other=i+half
                left=out[i];right=w*out[other]
                out[i]=left+right;out[other]=left-right
        size*=2
    if inverse:
        return [v/n for v in out]
    return out


def centered_fft(data, n):
    validate(data)
    mean=sum(data)/len(data)
    centered=[x-mean for x in data]
    energy=sum(x*x for x in centered)
    if energy<=0:raise RuntimeError('No native waveform energy')
    return fft(centered+[0]*(n-len(centered))),energy


def correlation_pair(a,b):
    fa,ea=a;fb,eb=b
    if len(fa)!=len(fb):raise RuntimeError('Native FFT sizes differ')
    corr=fft([x.conjugate()*y for x,y in zip(fa,fb)],inverse=True)
    norm=math.sqrt(ea*eb)
    return max(((min(1.0,abs(corr[lag].real)/norm),lag)
                for lag in range(-RADIUS,RADIUS+1)),key=lambda x:(x[0],-abs(x[1])))


def native_correlation(a,b):
    # Zero pad for *linear*, not circular correlation.
    n=1<<(len(a)+len(b)-1).bit_length()
    return correlation_pair(centered_fft(a,n),centered_fft(b,n))


def native_spectrum(data):
    validate(data)
    # 21.3 ms Hann, 10 ms hop, all positive-frequency bins to Nyquist.
    # Omit DC as in the 4 kHz diagnostic; retain temporal order and edges.
    mean=sum(data)/len(data)
    padded=(0,)*(NFFT//2)+tuple(x-mean for x in data)+(0,)*NFFT
    return tuple(tuple(abs(x) for x in fft([v*w for v,w in zip(
                 padded[start:start+NFFT],WINDOW)])[1:NFFT//2+1])
                 for start in range(0,len(data)+NFFT//2,HOP))


def native_low_band(spectra):
    # Compare the same passband before the box filter separately from full band.
    return tuple(frame[:LOW_BINS] for frame in spectra)


def ordered_similarity(a,b):
    bins=len(a[0])
    x=tuple(v for frame in a for v in frame)
    y=tuple(v for frame in b for v in frame)
    norm=math.sqrt(sum(v*v for v in x)*sum(v*v for v in y))
    if norm<=0:raise RuntimeError('No ordered spectral energy')
    # ±40 ms lag exactly; no elastic alignment or crop of unmatched energy.
    best=(-1,0)
    for lag in range(-4,5):
        d=lag*bins
        left,right=(x[-d:],y) if d<0 else (x,y[d:])
        score=min(1.,sum(v*w for v,w in zip(left,right))/norm)
        if score>best[0]:best=(score,lag)
    return best


def burst_summary(data):
    validate(data)
    quiet=active=longest=run=0
    for i in range(0,len(data)-FRAME+1,FRAME):
        if sum(v*v for v in data[i:i+FRAME])<100**2*FRAME:quiet+=1
        else:active+=1
    for value in data:
        if value==0:run+=1;longest=max(longest,run)
        else:run=0
    return {'samples':len(data),'active_frames':active,'rms_quiet_frames':quiet,
            'longest_exact_zero_samples':longest}


def high_band_fraction(spectra):
    # Bin centers >= 2 kHz (4 kHz decimator Nyquist); energy, not another gate.
    total=sum(v*v for frame in spectra for v in frame)
    if total<=0:raise RuntimeError('No native spectral energy')
    return sum(v*v for frame in spectra for v in frame[LOW_BINS:])/total


def compare_native_groups(groups, decimated=None):
    if set(groups)!={'ordinary','a','b'} or any(len(v)!=2 for v in groups.values()):
        raise RuntimeError('Expected exactly two actual native bursts per group')
    waves={(name,i):wave for name in sorted(groups) for i,wave in enumerate(groups[name],1)}
    for wave in waves.values():validate(wave)
    if decimated is not None and (set(decimated)!=set(groups) or any(len(v)!=2 for v in decimated.values())):
        raise RuntimeError('Native/decimated diagnostic identity mismatch')
    if decimated is not None and any(decimate_tone(waves[k])!=decimated[k[0]][k[1]-1] for k in waves):
        raise RuntimeError('Native/decimated burst samples mismatch')
    n=1<<(2*max(map(len,waves.values()))-1).bit_length()
    transforms={k:centered_fft(v,n) for k,v in waves.items()}
    spectra={k:native_spectrum(v) for k,v in waves.items()}
    native_low={k:native_low_band(v) for k,v in spectra.items()}
    summaries={k:burst_summary(v) for k,v in waves.items()}
    high={k:round(high_band_fraction(v),3) for k,v in spectra.items()}
    low=None if decimated is None else {(k,i):decimated_spectrum(w)
        for k,v in decimated.items() for i,w in enumerate(v,1)}
    result=[]
    for left,right in combinations(waves,2):
        corr,lag=correlation_pair(transforms[left],transforms[right])
        ordered,frame_lag=ordered_similarity(spectra[left],spectra[right])
        low_ordered,low_lag=ordered_similarity(native_low[left],native_low[right])
        row={'pair':f'{left[0]}/{right[0]}','repeats':[left[1],right[1]],
             'native_raw':round(corr,3),'native_lag_samples':lag,
             'native_ordered':round(ordered,3),'native_ordered_lag_frames':frame_lag,
             'native_low_ordered':round(low_ordered,3),'native_low_lag_frames':low_lag,
             'bursts':[summaries[k] for k in (left,right)],
             'high_band_energy_fraction':[high[k] for k in (left,right)]}
        if low is not None:
            score,offset=ordered_similarity(low[left],low[right])
            row.update(decimated_ordered=round(score,3),decimated_ordered_lag_frames=offset)
        result.append(row)
    return result
