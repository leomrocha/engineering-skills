# Trace peer-review findings to the higher-level review

Resource `R-SPEC-49-PEER`, revision 1.

Trace peer-review findings to the higher-level review

Scope: desk review using the historical MCO Phase II checklist

Stage: desk review using the historical MCO Phase II checklist

Prerequisites: Review peer review for this case.

Exceptions: No authorization for execution or approval follows from this record.

Stop: Route the peer-review results to the higher-level review owner.

Output: Identify the link between reviews and record what remains open.

Acceptance: Identify the link between reviews and record what remains open.

1. **item-peer_review** Review peer review for this case.

   Applies when: desk review using the historical MCO Phase II checklist

   Input: peer review

   Complete when: Record identifies peer review.

   Linked step or source: peer_review

2. **item-higher_review** Review higher review for this case.

   Applies when: desk review using the historical MCO Phase II checklist

   Input: higher review

   Complete when: Record identifies higher review.

   Linked step or source: higher_review

3. **item-results_reported** Review results reported for this case.

   Applies when: desk review using the historical MCO Phase II checklist

   Input: results reported

   Complete when: results reported agrees with True.

   Linked step or source: results_reported

interpretation: The board checklist asks whether the proper experts participate in peer reviews and whether results reach the higher-level reviews.

source_representation_url: https://discovery.larc.nasa.gov/pdf_files/mars_climate_orbiter_phaseII.pdf

Source: NASA, Report on Project Management in NASA by the Mars Climate Orbiter Mishap Investigation Board, Phase II, March 13, 2000, Section 5, Mission Success First management/review checklist (continued), p. 46, Independent/Peer Review. https://discovery.larc.nasa.gov/pdf_files/mars_climate_orbiter_phaseII.pdf
