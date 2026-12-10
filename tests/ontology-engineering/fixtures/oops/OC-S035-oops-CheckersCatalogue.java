// Test fixture of tests/ontology-engineering/test_oops_catalogue.py, in the form that
// src/ontology-engineering/oops/extract_oops.py reads. It is no copy of a source document.
class CheckersCatalogue {
    static final CheckerInfo[] CHECKER_INFOS_UNIMPLEMENTED = {
        new CheckerInfo(new CheckerId(2), List.of(new PitfallCategoryId('N', 1), new PitfallCategoryId('N', 2)),
            ImportanceLevel.IMPORTANT, "Fixture title" + " two",
            "Java text " + "two", Arity.ONE),
        new CheckerInfo(new CheckerId(3), List.of(new PitfallCategoryId('S', 1)),
            ImportanceLevel.CRITICAL, "Fixture title three",
            "Java text three", Arity.MULTIPLE),
    };
}
