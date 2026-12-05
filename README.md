# A07 E13 sensor calibration project

Provider: A07 / 241098114. This is a course cross-test project maintained by A07,
within the explicit two-source C/Make profile; it is not an external benchmark.

- Build: `make clean && make app`.
- Test: `make verify`; run: `./app`.
- Baseline: raw reading 20 + sensor offset 2 = 22, no dependency errors.
- Target: add a policy correction 3 = 25; intentionally omit `policy.h` from
  the `main.o` prerequisites, yielding exactly `MISSING(main.o, policy.h)`.
- Repair: add that prerequisite; do not change C source or other rules.
- Rebuild test: change `POLICY_CORRECTION` in `policy.h` from 3 to 5 without
  cleaning; the program must print 27. The macro value is not the program output.
- Only C, GCC, explicit Make rules and local headers are in scope.
