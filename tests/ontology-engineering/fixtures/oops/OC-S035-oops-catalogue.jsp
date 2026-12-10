<%-- Test fixture of tests/ontology-engineering/test_oops_catalogue.py, in the form that
     src/ontology-engineering/oops/extract_oops.py reads. It is no copy of a source document. --%>
<% if (List.of(1, 2).contains(pfIdNum)) { %>plain<% } %>
<% if (pfIdNum == 3) { %>title three<% } %>
<% if (pfIdNum == 23) { %>title twenty-three<% } %>
<% switch (importanceLevel) {
  case CRITICAL: %><span class="badge">Critical</span><% break;
  case IMPORTANT: %><span class="badge">Important</span><% break;
  case MINOR: %><span class="badge">Minor</span><% break;
} %>
