# Sources

The workflow is written in this skill's own words; nothing is copied from the pages below.

- [Flaky Tests at Google and How We Mitigate Them](https://testing.googleblog.com/2016/05/flaky-tests-at-google-and-how-we.html) — John Micco, Google Testing Blog, 2016. The definition used here, a test that both passes and fails on the same code; re-running and automatic quarantine as mitigations; the cost of investigating failures that turn out to be flaky. Checked 2026-12-06.
- [Where do our flaky tests come from?](https://testing.googleblog.com/2017/04/where-do-our-flaky-tests-come-from.html) — Jeff Listfield, Google Testing Blog, 2017. Larger tests are flaky more often, and re-running a failure on the same code may or may not pass, which is why one green re-run settles nothing. Checked 2026-12-06.
- [An Empirical Analysis of Flaky Tests](https://mir.cs.illinois.edu/marinov/publications/LuoETAL14FlakyTestsAnalysis.pdf) — Luo, Hariri, Eloussi and Marinov, FSE 2014. Root-cause categories from commits that fix flaky tests, led by async wait, concurrency and test order dependency; waiting on a condition as the common async fix; shared state behind order dependency. The hint names follow these categories. Checked 2026-12-06.
- [Flaky tests](https://docs.pytest.org/en/stable/explanation/flaky.html) — pytest documentation, 2026. Uncontrolled system state and reliance on test order as causes; plugins that rerun failures or randomize order; a non-strict xfail as a manual quarantine that is risky to keep. Checked 2026-12-06.
- [Eradicating Non-Determinism in Tests](https://martinfowler.com/articles/nonDeterminism.html) — Martin Fowler, 2011. Quarantine with a limit on count or time so that tests are not forgotten; isolation, asynchronous waits, remote services, time and resource leaks as the usual causes; polling or callbacks instead of bare sleeps. Checked 2026-12-06.
- [Common JUnit XML Format & Examples](https://github.com/testmoapp/junitxml) — junitxml repository on GitHub (the link redirects to sembi-oss/junitxml), 2026. `testsuites` or a single `testsuite` as the root, nested suites, a test case counted as passed unless it holds `skipped`, `failure` or `error`, and attributes that not every tool writes. Checked 2026-12-06.
- [Rerun Failing Tests](https://maven.apache.org/surefire/maven-surefire-plugin/examples/rerun-failing-tests.html) — Apache Maven Surefire, 2026. `flakyFailure` and `flakyError` for attempts that failed before a pass, `rerunFailure` and `rerunError` when every rerun failed, and the reported time being that of the last passing attempt. Checked 2026-12-06.
- [XML Processing Modules, XML security](https://docs.python.org/3/library/xml.html) — Python documentation, 2026. The billion laughs entity-expansion attack, and that Python's parsers sit on Expat, whose older versions may be vulnerable; the reason the script refuses any DOCTYPE. Checked 2026-12-06.

## Rules of thumb, not sourced

- Three or more runs before ranking, and two as the minimum for the script.
- The hint thresholds: a coefficient of variation of 1.0 with at least one second of spread, the list of round time limits and the 3 percent slack past them, two tests of a class failing in the same runs, at most five named tests for an order hint.
- Reading differing failure messages as a sign of a race or changing input, and same-count parameter ids that change between runs as unstable ids.
- Half of a run's executed tests failing, and at least five, as the line for the broken-run warning.
- Owner, ticket and expiry date on every quarantine. Fowler suggests a count or time limit; the three fields are this skill's choice.
- Reading a repeated test id in one report as an in-run retry. Reporters differ, which is why `--by-suite` exists.

The script was run on its synthetic samples and on generated adversarial reports only, not on reports from a real project.
