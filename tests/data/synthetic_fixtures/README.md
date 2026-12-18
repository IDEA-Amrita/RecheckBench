# Synthetic contract fixtures

Hand-written data used only by the contract tests. **Nothing here is a benchmark
scenario**: it has no real-world source, is never counted towards the 40-48 release
scenarios and must never be copied into the real fixtures directory.

The layout mirrors the real fixtures tree (`scenarios/<source_group>/<scenario_id>/`).
`S-900` to `S-999` are reserved for synthetic scenarios. Files are byte-exact; see
`.gitattributes`.
