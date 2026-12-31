# Documentation checks

Each test in this folder reads a document under `engineering/docs/` and fails when
the document and the code disagree, so that the documents can be trusted. Most compare
the document with what the code declares. `test_permission_matrix_statuses.py` calls
routes as each role and compares the answer with the document's table. When a test
fails, correct whichever of the two is wrong.

| Test file | Document | Checked against |
|---|---|---|
| `test_data_model_doc.py` | `docs/data-model.md`, the profile field groups | The `practitioners` model |
| `test_roles_and_permissions_doc.py` | `docs/roles-and-permissions.md`, the Roles, Permissions, and Permission matrix tables | `ROLE_PERMISSIONS`, `Permission`, and what each API route declares |
| `test_permission_matrix_statuses.py` | `docs/roles-and-permissions.md`, the Permission matrix table | The status each role gets from a route that declares what a row of the table names |

`permission_matrix.py` reads the Permission matrix table into rows for the two tests that use it.
