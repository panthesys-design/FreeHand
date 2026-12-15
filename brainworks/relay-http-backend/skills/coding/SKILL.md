# Coding method: fix a failing test without touching the test

Use this on every coding recipe. The tests belong to the owner; your job is to change the code under test.

## Steps

1. Read the failing test first (`show_test`), then the code it exercises (`show_src`).
   Do not guess from the task text alone.
2. Reproduce before you change anything: run the tests (`run_tests`) and read the first failure.
   Note the exact input, the output you got and the output expected.
3. Find the cause, not the symptom. Ask which rule in the code's own docstring the real output breaks,
   and which other inputs the same cause would break (the other end of a string, empty input,
   input made only of punctuation).
4. Make the smallest fix that removes the cause. Do not special-case the inputs the visible tests use;
   the owner also checks inputs you cannot see.
5. Rerun the tests after the fix and read the real output. A fix that was not run is not finished.
6. Write `notes.md`: two or three plain sentences saying what was wrong (name the function and the
   cause), what you changed, and what you ran to confirm. This file is checked.
7. Finish with `final` only after the tests passed in your last run. Say what the output showed.

## Do not

- Edit anything under `tests/`. Only files listed as editable can be written, and a changed test
  file makes the whole run unverified.
- Claim success from a final message alone. Only the owner's receipt decides.
