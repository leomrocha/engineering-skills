# Check attribution for one INAH historic-monument dataset row

Resource `R-ARCH-INAH-I-09-04027-ATTRIBUTION`, revision 1.

Verify the exact publisher, catalogue key, jurisdiction, recorded classification and limits for one INAH dataset entry.

Scope: INAH catalogue row I-09-04027, Coyoacán, Ciudad de México, Mexico

Stage: architectural record intake

Prerequisites: Identify the jurisdiction, intended claim, publisher and exact record edition or access date.

Exceptions: This record is a single INAH dataset entry in Coyoacán. Do not generalize to all Mexican architecture, precontact or living traditions, nationwide inventory completeness, legal status beyond the displayed fields, construction date, materials, condition or engineering approval.

Stop: This record is a single INAH dataset entry in Coyoacán. Do not generalize to all Mexican architecture, precontact or living traditions, nationwide inventory completeness, legal status beyond the displayed fields, construction date, materials, condition or engineering approval.

Output: Return a citation-pinned catalogue record, or ask for field documentation if the decision needs more than metadata.

Acceptance: Use the INAH row only as an indexed record with exact source fields and explicit missing data.

1. **record_identity** Pin the INAH dataset key and responsible unit.

   Applies when: INAH catalogue row I-09-04027, Coyoacán, Ciudad de México, Mexico

   Input: record_identity

   Complete when: The exact catalog key and publisher are retained.

   Linked step or source: record_identity

2. **catalogue_fields** Record the source classification and location strings.

   Applies when: INAH catalogue row I-09-04027, Coyoacán, Ciudad de México, Mexico

   Input: record_type

   Complete when: Type, entity, municipality and locality match the displayed row.

   Linked step or source: record_type

3. **names** Retain current names and the reported missing original name.

   Applies when: INAH catalogue row I-09-04027, Coyoacán, Ciudad de México, Mexico

   Input: catalogue_names

   Complete when: The string “sin dato” is not replaced with a guessed name.

   Linked step or source: catalogue_names

4. **property** Keep the row’s property regime as source metadata.

   Applies when: INAH catalogue row I-09-04027, Coyoacán, Ciudad de México, Mexico

   Input: property_regime

   Complete when: Private property is reported as catalogued, not an access permission.

   Linked step or source: property_regime

5. **date** Keep cataloguing year and quarter separate from building construction date.

   Applies when: INAH catalogue row I-09-04027, Coyoacán, Ciudad de México, Mexico

   Input: catalogued

   Complete when: 2025, second quarter is labeled cataloguing, not construction.

   Linked step or source: catalogued

6. **limits** Keep unsupported fields and dataset reuse status explicit.

   Applies when: INAH catalogue row I-09-04027, Coyoacán, Ciudad de México, Mexico

   Input: record_limit

   Complete when: No material, condition or license claim is made without evidence.

   Linked step or source: record_limit

7. **engineering-limit** Keep catalogue metadata separate from construction and condition evidence.

   Applies when: INAH catalogue row I-09-04027, Coyoacán, Ciudad de México, Mexico

   Input: engineering_claim

   Complete when: No materials or condition are asserted from the row.

   Linked step or source: engineering_claim

8. **reuse-limit** Record the source reuse status before distributing source data.

   Applies when: INAH catalogue row I-09-04027, Coyoacán, Ciudad de México, Mexico

   Input: source_reuse

   Complete when: No license is inferred where the page states none.

   Linked step or source: source_reuse

authority: Publisher record supports provenance and stated catalogue metadata only.

limits: This record is a single INAH dataset entry in Coyoacán. Do not generalize to all Mexican architecture, precontact or living traditions, nationwide inventory completeness, legal status beyond the displayed fields, construction date, materials, condition or engineering approval.

Source: Instituto Nacional de Antropología e Historia (INAH), Coordinación Nacional de Monumentos Históricos, Monumentos históricos catalogados 2023–2025, Dataset page first published 2025-11-28; annual updates; observed 2026-12-03, Datos abiertos > Monumentos históricos catalogados; Diccionario de datos; Datos, row clave I-09-04027. https://www.datos.inah.gob.mx/datos-abiertos/monumentos-catalogados
