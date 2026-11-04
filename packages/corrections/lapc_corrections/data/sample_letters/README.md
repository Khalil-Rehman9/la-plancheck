# Sample letters (synthetic)

The three `SYNTHETIC-00N.txt` files are **invented examples for tests only**. They were written by
the la-plancheck team to exercise the training pipeline (`python -m lapc_corrections.training`)
end to end; they are not LADBS correction letters and nothing in them describes a real project,
person, address, APN or permit. Only the LAMC / Government Code section numbers they cite are real
references, chosen so that every item maps to a row of `../corrections.yaml`.

Item 7 of `SYNTHETIC-003.txt` deliberately cites no section and uses no zoning keyword so that
tests can check the `topic: general` + `needs_review: true` path of the `label` stage.

Real letters never go in this directory (or anywhere in git). See `../README.md` for how they are
sourced, anonymised and kept under the gitignored `../work/` directory.
