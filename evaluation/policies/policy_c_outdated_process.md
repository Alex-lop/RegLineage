# Northstar Data Insights
## Data Broker Bulk Deletion Procedure

**Policy ID:** PRIV-DB-003  
**Version:** 1.0  
**Effective date:** January 1, 2025  
**Owner:** Data Operations  
**Approval status:** Synthetic evaluation document

### 1. Quarterly retrieval

Data Operations will sign in to any state-operated bulk deletion portal once per calendar quarter
and retrieve available deletion files. Automated retrieval is preferred. If automation is
unavailable, the team may postpone retrieval until the next quarterly cycle.

### 2. Identifier matching

The team will compare email addresses in the deletion file with email addresses in the production
customer table. Email addresses may be lowercased before matching. No other identifier
normalization is required. Northstar's standard SHA-256 implementation will be used for all files.

### 3. Records covered by deletion

For a matched email address, Data Operations will delete the source profile row from the production
customer table. Derived audience segments, scores, modeled attributes, archived exports, and backup
copies are outside the scope of this procedure.

If no matching row exists during the quarterly comparison, the request is closed as not found and
the identifier file is discarded.

### 4. Vendors

Northstar will notify material vendors of a completed deletion when commercially reasonable.
Vendors determine whether and when deletion is technically feasible under their own retention
policies.

### 5. Internal reporting

Data Operations records the total number of profile rows deleted each quarter. Individual request
statuses and transaction identifiers are not reported to a state portal unless the Agency sends a
separate written request.
