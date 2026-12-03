# Authorized Data

Resource `R-SEH-NTRS-AUTHORIZED-DATA`, revision 1.

Identify the data and confirm the recipient’s authorization before making technical data available.

Scope: NASA handbook desk review: authorized data

Stage: NASA systems engineering handbook desk review

1. **i-technical-data** Identify technical data in the review record.

   Applies when: NASA handbook desk review: authorized data

   Input: technical_data

   Complete when: A specific observation or case reference is recorded.

   Linked step or source: s-technical-data

2. **i-recipient** Identify recipient in the review record.

   Applies when: NASA handbook desk review: authorized data

   Input: recipient

   Complete when: A specific observation or case reference is recorded.

   Linked step or source: s-recipient

3. **i-is-recipient-authorized** Check recipient authorized in the review record.

   Applies when: NASA handbook desk review: authorized data

   Input: is_recipient_authorized

   Complete when: The reviewer confirms this condition.

   Linked step or source: s-is-recipient-authorized

authority: Handbook advice. Recorded inputs and deterministic reviewer checks are local applications.

source_representation_sha256: 3153ae2e53e29452d5997efafe280a5f05cd21b43a047e988a17e1dd5207a38e

source_representation_url: https://ntrs.nasa.gov/api/citations/20170001761/downloads/20170001761.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §6.6.1.2.3, printed p. 180 in NTRS 20170001761 PDF. https://ntrs.nasa.gov/api/citations/20170001761/downloads/20170001761.pdf
