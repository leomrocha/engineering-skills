# Separate a published repair mean from a worst-case limit

Resource `R-ESA-SR-ITEMS-REPAIR-EXAMPLE`, revision 1.

Separate a published repair mean from a worst-case limit

Scope: Historical SR REPAIR-EXAMPLE

Stage: Historical SR REPAIR-EXAMPLE

Prerequisites: Review mean repair for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-mean_repair** Review mean repair for this case.

   Applies when: Historical SR REPAIR-EXAMPLE

   Input: mean repair

   Complete when: mean repair agrees with one day.

   Linked step or source: mean_repair

2. **item-averaging_period** Review averaging period for this case.

   Applies when: Historical SR REPAIR-EXAMPLE

   Input: averaging period

   Complete when: averaging period agrees with one year.

   Linked step or source: averaging_period

3. **item-individual_maximum** Review individual maximum for this case.

   Applies when: Historical SR REPAIR-EXAMPLE

   Input: individual maximum

   Complete when: individual maximum agrees with one week.

   Linked step or source: individual_maximum

4. **item-applicability** Review applicability for this case.

   Applies when: Historical SR REPAIR-EXAMPLE

   Input: applicability

   Complete when: applicability agrees with published example only.

   Linked step or source: applicability

interpretation: The guide gives an example mean repair duration of one day over a year and a separate ceiling of one week for any repair. These example values have no authority over a new project.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §2.4.13, repair examples, PDF p. 22–23. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
