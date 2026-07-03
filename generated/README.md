# Generated output

Everything below this directory is reproducible output and may be removed after
an experiment. Source scenarios live in `scenarios/`; do not edit generated
`topology.clab.yaml`, `trace.json`, `address-plan.json`, or `route-plan.json`
as inputs.

Use these conventions to avoid accumulating ambiguous copies:

- `generated/compiled/<scenario>/` for `starnet compile` output;
- `generated/runs/<run-name>/` for dry runs, live runs, reports, and events.

Containerlab creates extra inventory, TLS, and backup files inside a live run
directory. They are runtime artifacts, not project source files.
