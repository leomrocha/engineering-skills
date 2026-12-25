# Log storage design

Document: LS-2
Edition: 6
Issued: 2026-04-30
Issuer: Platform office

## 1 Volume

The services write 2.4 GB of audit logs and 5.0 GB of access logs on each day.

## 2 Compression

A job compresses each audit log at the age of 30 days. A compressed audit log needs 25 % of its first size. The job does not compress access logs.

## 3 Calculation

The storage calculation uses months of 30 days. The storage is steady when the deletion on each day equals the volume of one day.
