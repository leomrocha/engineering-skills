# Measurement-series diagnostic example

1. Run `python -B eda_demo.py < input.json` to generate the four sets of plot coordinates offline. Input magnitudes share one explicitly named unit. Keep the measurements in acquisition order.

2. The synthetic example uses eight millimetre readings. The ordered sequence alternates around the middle while the distance between successive readings grows. The lag pairs reveal that structure. A count histogram alone loses the order.

3. The histogram uses bins of width 2 mm starting at the minimum. Upper edges belong to the following bin except at the final edge. The four bin counts are 2, 2, 1 and 3. Density has units of inverse millimetres. The integral of the four density bars is one.

4. The normal probability table pairs ordered measurements with theoretical normal scores. The analyst judges graphical fit. The program does not assign a normality verdict, significance level or causal conclusion.

5. Run `python -B verify.py` to replay the numerical and invalid-input checks. Use resource `R-SPEC-25-FOUR` to retain the four observed findings and any uncertainty in the interpretation.

6. The design follows NIST/SEMATECH e-Handbook §§1.3.3.14, 1.3.3.15, 1.3.3.21, 1.3.3.25 and 1.3.3.32. The bin origin, edge policy and resource limit are local choices for this small example. [Normal scores](https://www.itl.nist.gov/div898/handbook/eda/section3/normprpl.htm) · [Four-plot procedure](https://www.itl.nist.gov/div898/handbook/eda/section3/eda3332.htm)
