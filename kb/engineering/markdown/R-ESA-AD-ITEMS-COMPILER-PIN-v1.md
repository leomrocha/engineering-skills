# Define language and compiler boundaries

Resource `R-ESA-AD-ITEMS-COMPILER-PIN`, revision 1.

Define language and compiler boundaries

Scope: Historical AD COMPILER-PIN

Stage: Historical AD COMPILER-PIN

Prerequisites: Review language for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-language** Review language for this case.

   Applies when: Historical AD COMPILER-PIN

   Input: language

   Complete when: language agrees with identified standard.

   Linked step or source: language

2. **item-translator** Review translator for this case.

   Applies when: Historical AD COMPILER-PIN

   Input: translator

   Complete when: translator agrees with specific compiler.

   Linked step or source: translator

3. **item-nonstandard_features** Review nonstandard features for this case.

   Applies when: Historical AD COMPILER-PIN

   Input: nonstandard features

   Complete when: nonstandard features agrees with usage rules.

   Linked step or source: nonstandard_features

interpretation: Name the language edition and compiler and define whether compiler-specific extensions may be used. Evaluate tool support and maintenance implications where multiple languages are proposed.

source_representation_sha256: eba6481faac578f25f6e7ce7695e0e6004c41cfde85f61755341be42acd19a93

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf

Source: ESA, Guide to the software architectural design phase, PSS-05-04 Issue 1 Revision 1 (March 1995), §2.4.5, PDF p. 38. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-04_1_1%20-%20Guide%20to%20the%20software%20architectural%20design%20phase.pdf
