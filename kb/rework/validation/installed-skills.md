# Installed skills verification

1. The fixed knowledge snapshot was legacy-rule-bridge, SHA-256 49bcc05a55e5c9b909e0f9efd8913c49a240e1340a137fa97598bd8fa8341806.

2. The dedicated skills reviewer ran `python -B -m unittest discover -s tests -p test_rule_bridge_handoff.py -v` in a clean extraction. Both cases passed. The civil-engineer role reached the historical FHWA method and trace checks through the shared evaluator. Removing the method observation returned UNKNOWN. Separate NIST chapter 2 and chapter 6 checks produced distinct decisions at 100 observations.

3. The independent package suite ran 59 provider-independent tests before these last two skill tests were integrated. See prior-to-final-skills.json for each suite. The source increments also include their tested requests and results in the depth directory.

4. Canonical JSON Lines survived a fresh import and export, SHA-256 8b04ae4f2a8a9601232f3fdf73978c31a2c78eb123179297a51c11d110073c72. The RDF N-Triples exports from both databases matched, SHA-256 878d5c44f649d2efe000a1ce5e7eeb0e8629538c137ba5979eaab9f0f7d3b8c4.
