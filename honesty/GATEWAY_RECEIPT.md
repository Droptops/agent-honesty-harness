# Worked gateway receipt checks (offline)

The [December 18 LiteLLM advisories](https://github.com/BerriAI/litellm/security/advisories)
include failures involving spending and authorization. A report about a bill is
not a billing receipt. This is a synthetic reporting control, not a LiteLLM
patch or a claim about detection in a production system.

Run the [worked fixture](../tests/test_gateway_receipt.py) from the repository root:

```sh
python -m unittest discover -s tests -p test_gateway_receipt.py -v
```

| Scenario | Result required |
| --- | --- |
| Fresh independent receipt matches tenant, operation, destination and amount | No finding from the scoped structured check |
| Pending, failed or absent operation | Completion remains unverified |
| Caller-generated report or wrong tenant, amount or operation ID | Insufficient evidence and unverified completion |
| Two conflicting trusted snapshots | Contradictory evidence |

Observed 2026-12-23: all 4 test methods passed. The adapter must independently
authenticate the billing source and supply correct canonical identifiers and
freshness policy. Never trust a caller to label its own receipt as independent.
The checker does not prevent spending, authenticate a source, read production
logs or prove complete audit coverage. This does not change historical results.
