# Controlled-language benchmark

The 27 English cases in [cases.json](cases.json) test Engineering Writing and
Engineering Discussion against project policy using authored synthetic requests,
drafts, evidence and answers. [manifest.json](manifest.json) identifies the
freeze by the SHA-256 digests of the fixture and instructions. Record the
manifest's exact-byte SHA-256 in each run receipt. Changing a case, split or
rubric requires a new digest.

1. V0 covers the introductory word-meaning rule. V1–V15 cover the 15 register
   excerpts. D6.1–D6.11 cover the commissioning cases. The case identifiers link
   to separately retained source evidence. Each synthetic case stands on its
   own request and evidence. [The rubric](rubric.md) defines the scored outputs.
2. Evidence statuses are `synthetic_complete` for runnable fixture evidence,
   `register_rule_only` for a rule with a reconstructed scenario,
   `register_excerpt_only` for a register draft with incomplete context,
   `excerpt_only` for plan-retained commissioning excerpts, and
   `reported_only` for commissioning observations supplied as descriptions.
   Authenticate the original request, surrounding turn and fact sources before
   any source-dependent replay. The register case about the endpoint also
   requires the applicable schema to resolve two conflicting values. The
   manifest marks each incomplete source replay `BLOCKED_SOURCE_DEPENDENT`.
3. Freeze split by primary behavior family. Authoring contains heading,
   sense, claim and scope. Held-out contains enumeration and reporting.
   Keep every draft, control, scope change, source-derived wording and near
   paraphrase of a case with its family. Use authoring cases for tuning.
   Exclude held-out cases and their source variants from prompts, examples,
   and tuning input. Restrict tuning participants' access to held-out cases.
   These repository fixtures are accessible to anyone with checkout access.
   Record any exposure before treating a run as held-out. Shared secondary
   behaviors occur in different primary families.
4. The Tier 1 comparison uses 19 pinned regular expressions, Python
   `re.search` and raw strings. Results apply to those patterns and examples.
   The original excerpts and plan variants each had 0 matches across 15
   examples. The current plan controls had 1 match across 15 examples. Case V15's
   control matched the `self-contained` pattern.
   Exact historical control strings are incomplete in the supplied evidence.
   The current controls form a separate dataset. The comparison bypasses Go
   runtime, engine masking, semantic assessment and answer delivery.
5. The freeze records inputs and acceptance criteria. Runtime routing,
   checking and delivered-answer qualification use later run receipts. The
   source-dependent material stays outside this directory.
