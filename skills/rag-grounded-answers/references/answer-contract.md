# Answer contract and entailment review

## Answer shape

```json
{
  "abstained": false,
  "claims": [
    {
      "text": "One checkable statement.",
      "citations": [{"chunk_id": "w1", "quote": "exact span copied from chunk w1"}]
    }
  ]
}
```

An abstention is `{"abstained": true, "claims": []}`. Extra keys such as a `reason` are allowed and ignored by the checker. The context file lists the chunks exactly as they were shown to the model: `{"chunks": [{"id": "w1", "text": "..."}]}`.

## Prompt wording that carries the contract

Adapt the wording; keep the five rules.

1. Answer only from the numbered chunks below.
2. Split the answer into separate claims. One fact per claim.
3. For each claim give the chunk id and a quote copied character for character from that chunk. Do not shorten a quote with an ellipsis and do not join text from two places.
4. If the chunks do not contain the answer, set `abstained` to true and return no claims. If they contain part of it, answer that part and add a claim-free note about what is missing.
5. Do not add facts from memory. If the product allows general knowledge, put it in a separate field that is shown to the user as not sourced.

Rule 3 is what makes the mechanical check possible. Rule 4 needs explicit permission in the prompt, because a model that is only told to be helpful will answer anyway.

## What the mechanical check proves

| Check | Proves | Does not prove |
|---|---|---|
| Chunk id exists in the context | The source was in the prompt | That it is the right source |
| Quote found in the chunk | The words exist there | That they support the claim |
| Every claim has a citation | The model followed the format | That the citation is relevant |
| Numbers appear in a cited chunk | The figure was not invented outright | That it is the right figure for this claim |

## Entailment review

Run it after the mechanical check passes, on claims whose quotes verified.

For each claim the reviewer sees the question, the claim, the quote and the full cited chunk, and nothing else. The reviewer picks one label:

- supported: the quote, read in its chunk, is enough to state the claim
- partly supported: the claim adds a detail, scope or certainty that the quote lacks
- unsupported: the quote is about the topic but does not state the claim
- contradicted: the chunk says the opposite

Patterns worth looking for:

- negation and exceptions: the quote sits inside "does not", "except" or "unless"
- scope: the quote covers one product, date or region and the claim generalises
- conditions dropped: "after the first month" disappears from the claim
- joined facts: two correct quotes combined into a conclusion neither states
- certainty: "may" in the chunk becomes "will" in the claim

Who reviews:

- A person, on a random sample. State the sample size next to the rate.
- A second model pass that receives only the claim and the cited chunk. Treat its labels as a screen. Have a person check a sample of them, including a sample of the ones it marked supported, and report how often the two agreed.

Report the support rate over reviewed claims separately from the mechanical pass rate, and keep the unsupported examples. They are the test cases for the next prompt change.

## Abstention test

Use labeled questions of both kinds, with the retrieval output fixed:

| Question | System abstained | System answered |
|---|---|---|
| Answer is in the context | wrong abstention | check correctness and support |
| Answer is not in the context | correct | answered without evidence |

Tightening the prompt to stop unsupported answers usually raises wrong abstentions. Report both cells so the trade is visible.
