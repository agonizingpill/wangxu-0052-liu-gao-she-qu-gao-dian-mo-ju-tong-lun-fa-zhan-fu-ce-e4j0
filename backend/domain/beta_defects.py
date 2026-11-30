"""Evaluate a meaningful difference and the posterior predictive next-tray risk."""
from scipy.integrate import quad
from scipy.stats import beta,betabinom

MARGIN=.10


def compare(control,candidate):
    ca,cb=1+control["stuck"],1+control["total"]-control["stuck"]
    ta,tb=1+candidate["stuck"],1+candidate["total"]-candidate["stuck"]
    probability=quad(lambda p:beta.pdf(p,ta,tb)*beta.sf(p+MARGIN,ca,cb),0,1-MARGIN)[0]
    return min(1,max(0,float(probability))),float(betabinom.pmf(0,12,ta,tb))
