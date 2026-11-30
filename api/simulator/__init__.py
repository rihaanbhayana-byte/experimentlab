"""Playground simulator (docs/design.md §8, D-058).

Pure and seeded: scenarios with a hidden true effect, an event generator that assigns
visitors with the real `assignment.assign`, and the grading rule for a visitor's decision.
Events are generated on demand and never stored; `app.playground` feeds them to the
unchanged `analytics` aggregation and `app.results.analyze`, so the Playground shows
exactly what the stats engine says about real experiments. Everything here is SIMULATED
(CLAUDE.md rule 5).
"""
