# Change control procedure

Document: CP-31
Edition: 5
Issued: 2026-02-10
Issuer: Platform office

## 1 Scope and validity

This procedure applies to each change of a service in production. Edition 5 applies from 2026-03-01 and replaces edition 4.

## 2 Change classes

A change is class A when it alters a database schema or an external interface. A change is class B when it alters executable code and is not class A. Every other change is class C.

## 3 Additive schema changes

An additive schema change adds a table or a column and alters no existing table or column. An additive schema change is class B. This exception does not apply to a service with the criticality level 1. There, each schema change stays class A.

## 4 Approvals

A class A change needs 3 approvals. A class B change needs 2 approvals. A class C change needs 1 approval.

## 5 Freeze

No class A change enters production from the 20th day of a month to the last day of the same month. A change of class B or class C enters production on each day.

## 6 Freeze waiver

The change board can issue a waiver for one change. A valid waiver removes the freeze of section 5 for this change. A waiver is valid for 14 days. The day of issue is day 1.
