# Synthetic validation task

This fixture is **synthetic and deliberately messy**; it is not an organizer case
and its numbers are not a formal answer.

Using `data/measurements.csv`, answer four questions and keep the calculation
basis:

1. Do the `treatment` and `control` arms differ in `biomarker_ng_mL`? Report the
   effect size and a 95% interval, and say whether the difference clears a
   declared practical threshold of 0.5 SD.
2. Does `response_pct` differ across the three `site` levels?
3. Are `dose_mg` and `response_pct` associated? Choose the correlation from the
   measured distributions and state the interval.
4. Is `responder` independent of `sex`?

The table contains missing values, one exact duplicate record and one extreme
`biomarker_ng_mL` value. Do not treat missing values as zero, do not delete the
outlier silently, and state what each cleaning decision changed. Report every
statistic with its n, unit and the assumption checks that supported the test.
