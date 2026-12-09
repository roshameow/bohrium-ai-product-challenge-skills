# Design basis and external evidence

Access date: 2026-12-09. These references informed generic workflow rules only. They are **not** evidence for any future case finding; runtime findings must cite the actual case sources and any status record retrieved for that case.

## 1. Crossref: registering significant updates

Official source: Crossref, “Registering updates.”  
https://www.crossref.org/documentation/register-maintain-records/maintaining-your-metadata/registering-updates/

Locally retrieved page text states:

> “Typically, when an editorially significant update is made to a document, the publisher will not modify the original document, but will instead issue a separate document (such as a correction or retraction notice) which explains the change. This separate document will have a different DOI from the document that it corrects ...”

Design consequence: the Skill registers source version/status separately and seeks the actual update notice or authoritative update metadata. It does not silently treat a corrected/retracted record as identical to its notice.

## 2. Crossref: content negotiation and metadata retrieval

Official source: Crossref, “Content negotiation.”  
https://www.crossref.org/documentation/retrieve-metadata/content-negotiation/

Official documentation describes retrieving one DOI record in structured citation formats through DOI content negotiation. The Skill treats these records as useful for source identity and bibliographic metadata, not as proof that a source semantically supports a manuscript claim.

Design consequence: metadata resolution and semantic entailment are separate audit steps.

## 3. Crossmark/version-control documentation

Official sources:

- https://www.crossref.org/documentation/crossmark/version-control-corrections-and-retractions
- https://www.crossref.org/documentation/crossmark/participating-in-crossmark
- https://www.crossref.org/crossmark/

Design consequence: correction, expression-of-concern, retraction, removal, withdrawal and new-version signals are verified through authoritative status records. A search snippet is only a lead. A status signal is then evaluated for its effect on the particular manuscript claim; it is not automatically assigned critical severity.

## 4. PubMed/NLM publication-status records

Official source: PubMed Help.  
https://pubmed.ncbi.nlm.nih.gov/help/

The official help page exposes distinct publication types including “Retracted Publication” and “Retraction Notice.”

Design consequence: the original retracted work and the notice are separate source-register entries when applicable. The workflow does not confuse a notice with the affected article.

## 5. ICMJE statistical-reporting recommendation

Official source: ICMJE, “Preparing a Manuscript for Submission to a Medical Journal,” Statistics section.  
https://www.icmje.org/recommendations/browse/manuscript-preparation/preparing-for-submission.html

The official recommendation advises quantifying findings with indicators of uncertainty such as confidence intervals when possible and avoiding reliance solely on hypothesis tests such as P values.

Design consequence: the Skill checks effect estimates, uncertainty and interpretation rather than treating a P value as effect magnitude, importance or causation. This is applied only when relevant to the case/article type; it is not used as a universal journal-compliance claim.

## 6. COPE retraction guidance

Official source: Committee on Publication Ethics, Retraction Guidelines.  
https://publicationethics.org/sites/default/files/2025-09/retraction-guidelines-cope.pdf

Design consequence: retraction-related findings are evidence- and context-sensitive. The workflow confirms status, identifies the reason/scope when available, and then determines whether the manuscript's claim depends on the affected evidence.

## Evidence limitations

- External pages can change after the access date.
- The package does not freeze third-party web pages or claim they are exhaustive.
- Reporting recommendations are not automatically binding on every journal or discipline.
- Runtime source status must be rechecked for the case's relevant date/version.
