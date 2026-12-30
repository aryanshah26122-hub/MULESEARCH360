# Step 7 accounting and transaction evidence

## Controlled E5-E7 fixture assumptions

Master File v4.0 section 6 specifies T01-T07, C01-C03 and N01-N03 but does
not specify opening balances. The controlled tests assume, in rupees:
V1=50,000; A, B, C, D, E, F, Y, Z, P and Q=0; X=10,000; R=8,000.
These are assumed test inputs, not organizer-provided values. Other opening
balances can satisfy the expected outputs. E=0 makes T07 a 5,000 shortfall
before the seed credits. N02 also causes an 8,000 shortfall under these
assumptions because the N transactions are deliberately reverse-time.

Independent arithmetic: T01 gives A 30,000 and T02 gives B 20,000. T03
leaves A 5,000 and sends C 25,000. T04 leaves B 3,000 and sends D 17,000.
T05 leaves C 4,000 and sends E 21,000. T06 leaves D 2,000 and adds 15,000
to E. Thus A=5,000, B=3,000, C=4,000, D=2,000, E=36,000, totaling 50,000.
T07 precedes both seeds and carries no seed attribution.

For E7 T06 occurred at 10:25; the fixture assumes reversal effective at
10:29 and observed at 10:30 on 2026-12-01 UTC. The reversal times are not
official fixture values. At 10:29 the reversal is not yet known: D=2,000,
E=36,000. At 10:31 the known reversal removes T06: D=17,000, E=21,000.
Both totals are 50,000. E5-E7 are therefore PASS UNDER DOCUMENTED
ASSUMPTIONS, not unconditional official fixture verification.

## Accounting input and estimates

FIFO and proportional accounting use the same transaction-eligibility
function. SETTLED and POSTED are accounting-effective; FAILED, PENDING and
CANCELLED are excluded. Unknown statuses and missing statuses are explicitly
unsupported. Raw records remain available as observed evidence; graph and
chronology views identify their relationships as observations, not accounting
eligibility or proof of ownership.

Only the verified canonical in-memory V2 ledger receives the statusless
compatibility exception, after the frozen integrity check. V2 has no status
or reversal fields. Completion is inferred from its synthetic ledger
construction and disclosed in the result. This exception is not a general
statusless-upload policy.

FIFO reconstructs the pre-seed ledger using supplied opening balances and
eligible observed transfers, then consumes untracked and seed lots in FIFO
order. Proportional accounting uses integer paise and deterministic
largest-remainder allocation to seed-specific and untracked buckets. The
two methods use the same eligibility rules but can produce different
estimates. Both report search limits and modeled seed conservation. FIFO
also checks modeled ledger conservation.

Missing openings are marked unknown. A shortfall is reported by account and
transaction; the minimum-funding calculation introduces an untraced residual
for the estimate, without claiming its actual source or whether its true
funds were clean or tainted. Such estimates have low confidence. Modeled
ledger conservation is not verification of an incomplete real-world ledger.
FIFO and proportional accounting report low confidence when other transfers
share a seed timestamp. FIFO omits those transfers from its pre-seed replay;
proportional replay uses a deterministic order. Neither ordering is proven.

## Reversals and seeds

A known fully matched reversal cancels its original and reversal event in
the as-of accounting replay. Effective and observation times are checked
when a cutoff is supplied. Partial, duplicate, invalid and historically
unobservable reversals return a structured unsupported result. Ordinary
opposite-direction transfers are not inferred to be reversals.

For a flagged case, the default investigation seed is the earliest eligible
incoming credit among triggered-rule evidence. Equal timestamps are resolved
by transaction ID. The response records the source rules and labels the
selection assumed; if there is no eligible evidence, it reports unavailable.
An investigator can still choose a reported transaction explicitly. For non-V2 inputs, the caller must explicitly provide a complete observed ledger, including reversal records; otherwise selection is unavailable.

Partial seed amounts are not specified as mandatory in Master v4.0 or v5.0
and are currently unsupported; they are never silently promoted to whole
transactions. Seeds that overlap already attributed funds are rejected with
the affected IDs and observed seed transactions. Cumulative movement can
exceed the original seed after circulation; it is not additional unique value.
The hop boundary is an attribution boundary, not a recovery or ownership claim.

## Consumer scope and remaining limitations

Case JSON and PDF include the assumed seed or its unavailable reason; graph
JSON and GraphML identify observed graph evidence. FIFO and proportional APIs
expose qualification warnings, shortfalls and conservation. Frontend
investigation panels show those warnings. The frozen model feature pipeline
and R1-R8 definitions are intentionally unchanged. General status/reversal
semantics for future organizer datasets in graph-derived model features and
behavioral rules require separate compatibility work; V2 itself has no such
fields. Historical model-feature cutoff correctness remains Step 9.

The measured warm V2 examples on this machine were FIFO 0.298/0.410/0.516 s,
proportional 0.272/0.633/0.921 s for early/middle/late sample transactions,
and sampled chronological trails below 0.001 s. A concurrent-load late FIFO
sample before the timestamp-index optimization took 2.179 s. These are not
cold-start guarantees.

Policy C2 remains provisional. Recalculation on the existing 200-account
synthetic validation set produced TP=20, FP=2, FN=0, TN=178; 17 Critical,
5 High, 152 Medium, 26 Low, 22 batch candidates, and zero unresolved
critical-rule evaluations. No threshold or historical report was changed.
These are not held-out or real-world performance claims.

A later seed is also rejected once any earlier attribution reaches the hop
boundary, because subsequent overlap cannot be ruled out. This conservative
safeguard can reject independent seeds.

## Regression evidence

The final backend regression on this workspace passed 142 tests
(29 dependency warnings). The frontend suite passed 12 tests and the Vite
production build passed with a chunk-size warning. The focused tests cover
the documented E5-E7 fixtures, status and reversal handling, the two
accounting methods, default seeds, overlap safeguards and complaint exports.
No live-browser verification was performed in this step.

Full reversals with potentially relevant intervening transfers return an
unsupported result rather than inventing how interim allocations were undone.
