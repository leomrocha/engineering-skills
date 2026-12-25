# Component list

Document: AR-3
Edition: 11
Issued: 2026-08-25
Issuer: Architecture office

## 1 collector

The component collector reads the message Reading. It passes the field interval_s on without a change.

## 2 store

The component store reads the data of the component collector. It passes the field interval_s on without a change.

## 3 aggregator

The component aggregator reads the message Reading. It converts the field interval_s into hourly totals and passes only the totals on.

## 4 billing

The component billing reads the data of the component aggregator.

## 5 report

The component report reads the data of the component store. It passes the field interval_s on without a change.

## 6 alarm

The component alarm reads the data of the component store. It converts the field interval_s into a count of missed readings and passes only the count on.

## 7 pager

The component pager reads the data of the component alarm.

## 8 export

The component export reads the data of the component report. It writes the field interval_s into a file.

## 9 archive

The component archive read the data of the component store. The operator removed the component archive on 2026-05-01.
