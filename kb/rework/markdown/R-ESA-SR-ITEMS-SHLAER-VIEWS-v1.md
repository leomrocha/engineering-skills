# Match information, lifecycle and action-level views

Resource `R-ESA-SR-ITEMS-SHLAER-VIEWS`, revision 1.

Match information, lifecycle and action-level views

Scope: Historical SR SHLAER-VIEWS

Stage: Historical SR SHLAER-VIEWS

Prerequisites: Review attributes and relations for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Recheck the indicated source item.

Output: Record the reviewed mapping for this source case.

Acceptance: Record the reviewed mapping for this source case.

1. **item-attributes_and_relations** Review attributes and relations for this case.

   Applies when: Historical SR SHLAER-VIEWS

   Input: attributes and relations

   Complete when: attributes and relations agrees with information model.

   Linked step or source: attributes_and_relations

2. **item-events_and_messages** Review events and messages for this case.

   Applies when: Historical SR SHLAER-VIEWS

   Input: events and messages

   Complete when: events and messages agrees with state and communication models.

   Linked step or source: events_and_messages

3. **item-action_data_access** Review action data access for this case.

   Applies when: Historical SR SHLAER-VIEWS

   Input: action data access

   Complete when: action data access agrees with process model.

   Linked step or source: action_data_access

interpretation: The information model describes entities and relationships. State diagrams and messages describe lifecycle changes; action-level flow and access models describe operations and data usage.

source_representation_sha256: 9df8bac50e0ce3cfcd3db081784367484f514a552a205f304782236f4afc2e22

source_representation_url: https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf

Source: ESA, Guide to the software requirements definition phase, PSS-05-03 Issue 1 Revision 1 (March 1995), §3.4.3, PDF p. 34. https://archives.esac.esa.int/hsa/legacy/ADP/SPIRE/SPIRE_docs/SPIRE_Internal_Documents/001966_DOC_ESA_PSS%2005%20(all)%20%2B%20BSSC(96)2/PSS-05-03_1_1%20-%20Guide%20to%20the%20software%20requirements%20definition%20phase.pdf
