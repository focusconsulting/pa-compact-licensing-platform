# Documentation checks

The tests in this folder test no behaviour. Each one reads a document under
`engineering/docs/` and fails when the document and the code disagree, so that the
documents can be trusted. When one fails, correct whichever of the two is wrong.

| Test file | Document | Checked against |
|---|---|---|
| `test_data_model_doc.py` | `docs/data-model.md`, the profile field groups | The `practitioners` model |
| `test_roles_and_permissions_doc.py` | `docs/roles-and-permissions.md`, the Roles, Permissions, and Permission matrix tables | `ROLE_PERMISSIONS`, `Permission`, and what each API route declares |
