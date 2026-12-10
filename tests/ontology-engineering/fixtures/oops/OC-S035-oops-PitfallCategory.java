// Test fixture of tests/ontology-engineering/test_oops_catalogue.py, in the form that
// src/ontology-engineering/oops/extract_oops.py reads. It is no copy of a source document.
class PitfallCategory {
    static {
        create(id2category, new PitfallCategoryId('N', 1), null, "Fixture category");
        create(id2category, new PitfallCategoryId('N', 2), new PitfallCategoryId('N', 1), null);
        create(id2category, new PitfallCategoryId('S', 1), null, "Fixture structure");
    }
}
