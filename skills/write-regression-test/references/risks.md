# Risk matrix

Pick tests by what could go wrong, not by which lines are uncovered.

| Failure mode | Evidence that catches it |
| --- | --- |
| Wrong boundary handling | A small table of boundary and ordinary inputs: empty, one, many, maximum, just past maximum |
| Contract mismatch between components | An integration or contract test using the real serialization, not hand-built objects |
| Duplicate or missing side effects | Assert the final state and the number of effects: one row, one message, one charge |
| Nondeterminism | Fixed seed and clock, then repeated runs under controlled concurrency |
| Error reported as success | Assert that the error propagates and that no partial write remains |
| Silent data loss in conversion | Round-trip test: write, read back, compare with the original |
| Authorization gap | A negative test for each role that must be refused, not only the role that is allowed |

## How much testing

Scale to impact and uncertainty.

- A reversible wording change usually needs a look, not a new automated test.
- A bug fix needs one test that fails without the fix.
- A change to persistence, money, permissions or a public interface needs evidence across the boundary it touches.

## Signs a test will not hold

- It passes when the assertion is deleted.
- It mocks the function it claims to test.
- Its expected value was copied from the current output without checking that the output is right.
- It depends on test order, wall-clock time or network access.
- It checks that a function was called but not what the call did.
