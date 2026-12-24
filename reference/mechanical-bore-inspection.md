# Mechanical engineering use case: check a bore diameter

[Mechanical engineer profile](../profiles/disciplines.md#1-mechanical-engineer) · [Technical reference index](technical.md#source-editions-and-worked-records)

For this example, select **Feature Tolerances** in the installer. Paste this request into the assistant:

> Use Feature Tolerances. Drawing A allows a bore diameter from 19.95 mm to 20.05 mm, inclusive. The inspection record gives 20.03 mm. Does the bore meet the drawing limits?

**Expected answer:** `WITHIN`. The example measurement of 20.03 mm falls between the two drawing limits.

[![Bore diameter on a millimetre scale. The 20.03 mm measurement falls inside the inclusive interval from 19.95 to 20.05 mm.](../images/bore-diameter-check.svg)](../skills/feature-tolerances/SKILL.md#scalar-record-and-operation)
