# Two-Stage Filtering Reduces Bench Sensor Drift

## Abstract
Low-cost environmental sensors drift over long deployments. We propose a two-stage filter that couples a moving-average front end with a learned residual corrector. In a randomized bench experiment with 48 sensors we reduced the median drift error from 18% to 5.4% over 24 hours.

## 1 Introduction
Drift corrupts long-term environmental records, and periodic recalibration is not always feasible in the field.

## 2 Methods
We randomly assigned 48 sensors to a control group (factory calibration) and a treatment group (two-stage filter). Each sensor logged at 1 Hz for 24 hours.

## 3 Results
Figure 1 shows the drift error over 24 hours for both groups. The median drift error fell from 18% to 5.4% (n = 48, p < 0.001). Table 1 lists the per-band results; the improvement held in every temperature band. Figure 2 is a schematic of the two-stage filter, not measured data.

## 4 Discussion
The filter helps under the tested conditions, but the effect depends on the sensor family. We did not test chemical sensors.

## 5 Limitations
We did not test sensors in the field, only on the bench, and we did not report stability beyond 24 hours.

## 6 Conclusion
A two-stage filter can cut bench drift error substantially; field validation is still needed.
