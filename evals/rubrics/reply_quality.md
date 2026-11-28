# Reply-quality rubric (LLM judge, Claude Haiku; 1-10 per criterion, pass >= 8)
1. **Accuracy against the database state:** every time, dock and status in the reply matches the tool output given.
2. **No over-promising:** never says a slot is booked unless the engine confirmed it; never invents a slot or a rule.
3. **Clarity for a driver on a phone:** short, plain, one question at most, in the driver's language and script.
Return JSON: {"accuracy": n, "no_overpromise": n, "clarity": n, "notes": "..."}.
