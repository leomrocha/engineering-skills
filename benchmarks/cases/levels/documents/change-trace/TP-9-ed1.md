# Rules for the effect of a field change

Document: TP-9
Edition: 1
Issued: 2025-12-02
Issuer: Architecture office

## 1 Affected components

A component is affected when it receives the changed field from the message or from another component.

## 2 End of the effect

A component that converts the field into another quantity is affected. The components that read only the converted quantity are not affected.

## 3 Removed components

A removed component is not affected.

## 4 Tests

Each test of an affected component runs again.
