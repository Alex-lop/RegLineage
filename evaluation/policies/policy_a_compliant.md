# Northstar Data Insights
## DROP Deletion Request Policy

**Policy ID:** PRIV-DB-004  
**Version:** 2.0  
**Effective date:** August 1, 2026  
**Owner:** Privacy Operations  
**Approval status:** Synthetic evaluation document

### 1. Purpose and scope

This policy governs Northstar Data Insights' processing of consumer requests received through
California's Delete Request and Opt-out Platform (DROP). It applies to personal information
maintained in Northstar's capacity as a data broker. It does not determine whether information is
exempt from deletion; the Legal Department must document any claimed exemption.

### 2. DROP access

Privacy Operations must download each selected consumer deletion list from DROP at least once
every 45 calendar days. The team may use the approved automated connection. If that connection
cannot complete a timely download for any reason, the assigned analyst must download the list
manually through Northstar's DROP account. A connection failure not caused by Northstar must be
reported to the Agency in writing through the DROP account within 45 calendar days after
Northstar's last access.

### 3. Matching

For every downloaded list, Privacy Engineering must compare the supplied consumer identifiers
against applicable personal information in Northstar's records. Before comparison, identifiers
must be standardized as required by the DROP specification, including case normalization,
permitted character handling, and prescribed formatting for dates of birth, ZIP codes, and phone
numbers. The team must use the hashing algorithm supplied with the deletion list and must apply the
specified procedure for combined identifiers.

### 4. Deletion and suppression

For each match, Northstar must delete all personal information associated with the matched
identifier that is subject to deletion, including inferences based in whole or in part on personal
information collected from third parties or in a non-first-party capacity. Deletion must cover
active systems and must address archived and backup systems under the applicable restoration rule.

Northstar may retain only the minimum personal information necessary to maintain the deletion
request and prevent later sale or sharing, unless an applicable statutory exemption permits
otherwise. That retained information may not be used for another purpose. Unmatched identifiers
must remain on the suppression list so newly collected records are checked before personal
information is sold or shared.

### 5. Service providers and contractors

Vendor Management and Privacy Operations must direct every service provider and contractor holding
personal information associated with a matched identifier to delete that information. Completion
must be tracked in the deletion case record.

### 6. DROP status reporting

At every DROP access session after the first, Privacy Operations must report the status of every
deletion request received during the previous access session. The report must include the
transaction identifier and the applicable DROP response code. For a manual access session, the
prior statuses must be uploaded before a new list is downloaded, using the required
machine-readable CSV format.

### 7. Evidence and escalation

Each case must retain the access date, matching result, deletion evidence, vendor confirmations,
response code, and report date. Potential exemptions, failed downloads, failed deletions, and
uncertain matches must be escalated to the Legal Department.
