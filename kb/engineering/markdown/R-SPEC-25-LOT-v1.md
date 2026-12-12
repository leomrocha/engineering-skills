# Apply the specified one-sample lot-record threshold

Resource `R-SPEC-25-LOT`, revision 1.

Apply the specified one-sample lot-record threshold

Scope: synthetic approved single random sampling plan n=50 c=1, valid integer counts

Stage: synthetic approved single random sampling plan n=50 c=1, valid integer counts

Prerequisites: Review random sample size for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: If the completed random sample has two or more defective units take the rejection branch; if the plan or sample differs, use its applicable rule.

Output: Under the stated plan take the acceptance branch for this lot.

Acceptance: Under the stated plan take the acceptance branch for this lot.

1. **item-random_sample_size** Review random sample size for this case.

   Applies when: synthetic approved single random sampling plan n=50 c=1, valid integer counts

   Input: random sample size

   Complete when: random sample size agrees with 50.

   Linked step or source: random_sample_size

2. **item-approved_acceptance_number** Review approved acceptance number for this case.

   Applies when: synthetic approved single random sampling plan n=50 c=1, valid integer counts

   Input: approved acceptance number

   Complete when: approved acceptance number agrees with 1.

   Linked step or source: approved_acceptance_number

3. **item-sample_defective_units** Review sample defective units for this case.

   Applies when: synthetic approved single random sampling plan n=50 c=1, valid integer counts

   Input: sample defective units

   Complete when: sample defective units is at most 1.

   Linked step or source: sample_defective_units

interpretation: For a single (n,c) random sample, more than c defective units gives the rejection branch. The values 50 and 1 here are illustrative project inputs.

source_representation_url: https://www.itl.nist.gov/div898/handbook/pmc/section2/pmc22.htm

Source: NIST/SEMATECH, e-Handbook of Statistical Methods, web edition inspected 2026-12-03, 6.2.2, Single sampling plans. https://www.itl.nist.gov/div898/handbook/eda/section3/eda33e.htm
