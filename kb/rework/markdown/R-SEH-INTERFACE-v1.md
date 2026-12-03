# Identify a design interface from the ConOps

Resource `R-SEH-INTERFACE`, revision 1.

Identify a design interface from the ConOps

Scope: interface review during system formulation

Stage: interface review during system formulation

Prerequisites: Identify the source endpoint.

Exceptions: This procedure selects a next review action. It grants no approval, waiver or authorization to execute a provider.

Stop: Obtain the missing interface field.

Output: Maintain the interface description as the architecture changes.

Acceptance: All named checks are supported in this project record.

1. **check-origin** Identify the source endpoint.

   Applies when: interface review during system formulation

   Input: origin

   Complete when: Origin is recorded.

   Linked step or source: origin

2. **check-destination** Identify the receiving endpoint.

   Applies when: interface review during system formulation

   Input: destination

   Complete when: Destination is recorded.

   Linked step or source: destination

3. **check-stimulus** Record the event or stimulus at the interface.

   Applies when: interface review during system formulation

   Input: stimulus

   Complete when: Stimulus is stated.

   Linked step or source: stimulus

4. **check-characteristics** Identify special interface characteristics.

   Applies when: interface review during system formulation

   Input: characteristics

   Complete when: Characteristics or their explicit assessment are recorded.

   Linked step or source: characteristics

source_representation_sha256: 8eeb4887a4dc57a23049da7dd2ed556833cf98e214b240468d987873164ff688

source_representation_url: https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf

Source: NASA, Systems Engineering Handbook, NASA/SP-2016-6105 Rev 2, §6.3.1.2.2, Conduct Interface Management during System Design Activities, p. 137. https://www.nasa.gov/wp-content/uploads/2018/09/nasa_systems_engineering_handbook_0.pdf
