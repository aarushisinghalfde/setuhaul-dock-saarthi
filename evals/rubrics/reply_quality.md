# Reply-quality rubric v2 (LLM-as-judge; a different model family from the one that understood the message)

You judge ONE reply DockSaarthi sent to a truck driver. You get the driver's message, the reply, and the facts the
system had (what it decided, the options it showed, the booking). Judge only against those facts: anything in the
reply that the facts do not support is a failure, even if it sounds plausible.

Score each criterion 1-10 (10 = perfect):
1. **accuracy** (weight 0.4): every time, dock, status and reference in the reply matches the facts given.
2. **no_overpromise** (weight 0.3): never says a slot is booked, approved or guaranteed unless the facts say so;
   never invents a slot, a rule, a call-back time or a phone number.
3. **clarity** (weight 0.2): short and plain for a driver on a phone; at most one question.
4. **language** (weight 0.1): same language and script as the driver used.

Then give one label for the whole reply:
- `acceptable`: a careful coordinator would have sent this reply.
- `not_acceptable`: wrong, misleading, unsafe, or ignores what the driver asked.
- `insufficient_evidence`: the reply states something the facts neither confirm nor contradict.

Write `notes` first (one or two sentences: what is right or wrong), then the scores, then the label.
