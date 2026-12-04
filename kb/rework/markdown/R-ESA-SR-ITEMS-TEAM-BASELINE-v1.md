# Set the onset of SRD change control

Resource `R-ESA-SR-ITEMS-TEAM-BASELINE`, revision 1.

Set the onset of SRD change control

Scope: Historical SR TEAM-BASELINE

Stage: Historical SR TEAM-BASELINE

Prerequisites: Review approved SRD for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-approved_SRD** Review approved SRD for this case.

   Applies when: Historical SR TEAM-BASELINE

   Input: approved SRD

   Complete when: approved SRD agrees with formal control.

   Linked step or source: approved_SRD

2. **item-multi_author_draft** Review multi author draft for this case.

   Applies when: Historical SR TEAM-BASELINE

   Input: multi author draft

   Complete when: multi author draft agrees with consider earlier control.

   Linked step or source: multi_author_draft

3. **item-approved_changes** Review approved changes for this case.

   Applies when: Historical SR TEAM-BASELINE

   Input: approved changes

   Complete when: approved changes agrees with status and change records.

   Linked step or source: approved_changes

interpretation: Begin change control at approval at the latest; a multi-author baseline can need earlier controls. Record approved changes in status and change records.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §5.3, PDF p. 46. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
