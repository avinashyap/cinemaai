# Knowledge Architecture

## Provenance model (Requirement 5)

Every research finding declares exactly one origin:

| Provenance | Meaning | `source_url` |
|---|---|---|
| `search_provider` | Retrieved by the SearchProvider | **Required**, and must be a URL the provider actually returned |
| `client_brief` | Stated in the client brief | none (`source_ref` instead) |
| `uploaded_document` | From an operator-supplied document | none (`source_ref` = document name) |
| `user_input` | Operator-supplied source or note | optional |
| `internal_knowledge` | The model's own knowledge | **Forbidden** — this is not a citation |

Enforced in three places, deliberately redundant:

1. **Prompt** (`research/v1.0.md`) — instructs, and explains why.
2. **Contract** (`ResearchFinding` validators) — a `search_provider` finding
   without a URL, or an `internal_knowledge` finding with one, fails validation.
3. **Guard** (`ResearchAgent.validate_citations`) — cross-checks every cited URL
   against the set the SearchProvider actually returned. A hallucinated but
   well-formed URL is caught here and halts the run.

## Confidence propagation

`ResearchDossier.confidence` reflects evidence quality (≈0.45 offline, ≈0.78
with corroborating search in the reference run). The Strategy prompt instructs
that strategy confidence may not exceed its evidence, and `ApprovedConcept`
carries `dossier_confidence` forward — so a concept built on an unverified
dossier is auditable as such at the end of the chain.

## Open questions

The dossier's `open_questions` are a first-class output, not an apology. They
direct the next research pass and prevent downstream false certainty.
