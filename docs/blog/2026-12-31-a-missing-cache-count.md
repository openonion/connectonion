# A missing cache count

Consider two model responses. One reports zero cache writes. The other
omits the count. An estimator that turns both into zero can give a precise
answer even when it has too little information.

We tested a proposed pricing change with the same input on either side of
a date boundary. Once the calculation needs a separate write count, a
missing count leaves the estimate unknown. An explicit zero still gives
a number. This experiment leaves the live estimator alone. Before using
it for billing we still need to check which counts each provider returns.
