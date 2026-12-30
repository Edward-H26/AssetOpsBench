# Public working memory and answer reading

The board of `agents/Causal_Diagnosis_Agent_next/working_memory/` retains public facts, knowledge, observations, exact call arguments,
commitments, refuted answers, notifications and tied notes. Text and JSON views
share the ordered `_parts` iterator, with the status last. Refused calls do not
become retained answers. Repeated calls include refused attempts; different
arguments form different groups. Repeated plans and clock ticks do not reset
the consecutive-turn stall counter.

The answer reader `tool_answers.read` in `agents/utils/tool_answers.py`
normalizes envelopes, plain text, refusal marks and final-line receipts.
`split_receipt` recognizes a JSON object on the final line when it carries
`steps_left` and follows an answer.
The metering layer imports the shared receipt reader, so existing controller
and framework imports resolve to that same function. Unexpected reader errors
carry their class under `guard`; expected malformed input returns a named
refusal without a guard.
The normalized answer must also remain encodable after JSON escape decoding.
Lone Unicode surrogates in nested results, status, notifications, observations
or receipts are refused before entering memory; complete pairs are preserved.
The legacy object and receipt helpers keep their decoding behavior.

The three answer forms read objects, numeric records with public ranges, and
text. The board attaches the episode's observation number and declared words
to text rows. A form error becomes a tool-named note and is not retained as a
successful answer.
Normalized observation rows are checked before any fact, knowledge, commitment
or observation is retained. Invalid identifiers, numeric metadata, text, word
lists and range flags produce a tool-named refusal and note. Missing text-row
identifiers and numbers are assigned by the board; numeric rows retain their
served identifiers. Extra public metadata remains available.

Compaction retains original observation rows and their identifiers. Recall is
scoped to one following board. Summary-cited identifiers pin their entries;
retiring notes shifts the turn boundaries used to order summary entries.
Compaction changes no paid-unit state or live kind ledger.

## Integration still required

Follow-up scope and ownership boundaries are listed in
`CausalDiagnosis/docs/plan-memory-handoff.md`. The work of tasks 4 and 5 also
fills the prompt assembler `prompt/assembler.py`. The tests of the prompt
package and the ranking, cluster, viewer and training implementations remain
with their respective owners.

The controller supplies the kind ledger, marks planning turns and absorbed
observations, assigns model candidates and the differential, and retires notes
when their tied state passes. Facts, candidate lists, differentials and successful
advice answers retire their corresponding ties on the board. Other state changes
are reported through `retire_notes(passed)`.

The controller supplies request-fit callbacks and the earlier-turn summarizer
to `compact`, and drops recalled rows when its actual context cannot hold them.
It transfers an unexpected answer-reader `guard` to the call record and adds
the called tool's name to the refusal. Registered QA and scripted ports share
this memory through the declared episode driver. Image payloads stay in
answered-call records and enter capable backends as image parts; text and JSON
board sections show their descriptors. Complete mapped episodes still need the
remaining kind, binding and advice integrations.
The offline controls do not establish served-model quality or official matcher
parity.

## Checks and controls

```bash
PATH=$PWD/.venv/bin:$PATH python -m pytest CausalDiagnosis/agents CausalDiagnosis/frameworks/AssetOpsBench/tool_servers -q
```

Controls use different call arguments, new observations on every planning turn,
unrelated note ties, refused opening calls, removal of summary entries from a
copy, and an injected unexpected receipt-reader exception. The receipt identity
test fails if the metering layer keeps a separate implementation. The existing
agent's receipt and episode tests remain in place.

These shared answer-form changes move every run identity. Label tables and fitted
tables stay unchanged; no stored table or recorded run is regenerated here.
