"""Write ``engineering/docs/data-model-diagram.md`` from the tables in a migrated database.

The diagram is read from the database, not from the models, so it shows what the migrations
build. Run ``just migrate`` and then ``just schema-diagram`` after adding or changing a migration.
"""

from pathlib import Path

import psycopg2

from licensing_api.config import Settings

API = Path(__file__).parents[1]
DOCUMENT = API.parent / 'docs' / 'data-model-diagram.md'
MIGRATIONS = API / 'db-migrations'

# The migration tool's own tables are not part of the data model.
BOOKKEEPING_TABLES = ('_yoyo_log', '_yoyo_migration', '_yoyo_version', 'yoyo_lock')
# Columns that record which user wrote a row. Every table has some, so they get their own diagram.
AUDIT_COLUMNS = ('created_by', 'updated_by', 'changed_by')
TYPE_NAMES = {'timestamp with time zone': 'timestamptz', 'character': 'char'}

COLUMNS_QUERY = """
    SELECT c.table_name, c.column_name, c.data_type
      FROM information_schema.columns c
      JOIN information_schema.tables t USING (table_schema, table_name)
     WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'
       AND c.table_name <> ALL(%s)
     ORDER BY c.table_name, c.ordinal_position
"""
PRIMARY_KEYS_QUERY = """
    SELECT rel.relname, att.attname
      FROM pg_index idx
      JOIN pg_class rel ON rel.oid = idx.indrelid
      JOIN pg_attribute att ON att.attrelid = rel.oid AND att.attnum = ANY(idx.indkey)
     WHERE idx.indisprimary AND rel.relnamespace = 'public'::regnamespace
"""
# Unique on its own: one column, and no WHERE clause limiting the rows it covers.
UNIQUE_COLUMNS_QUERY = """
    SELECT rel.relname, att.attname
      FROM pg_index idx
      JOIN pg_class rel ON rel.oid = idx.indrelid
      JOIN pg_attribute att ON att.attrelid = rel.oid AND att.attnum = idx.indkey[0]
     WHERE idx.indisunique AND NOT idx.indisprimary AND idx.indnatts = 1 AND idx.indpred IS NULL
       AND rel.relnamespace = 'public'::regnamespace
"""
# One row per foreign key: its columns in order, and whether every one of them is NOT NULL.
FOREIGN_KEYS_QUERY = """
    SELECT child.relname,
           array_agg(att.attname::text ORDER BY key.position),
           parent.relname,
           bool_and(att.attnotnull)
      FROM pg_constraint con
      JOIN pg_class child ON child.oid = con.conrelid
      JOIN pg_class parent ON parent.oid = con.confrelid
      CROSS JOIN LATERAL unnest(con.conkey) WITH ORDINALITY AS key (attnum, position)
      JOIN pg_attribute att ON att.attrelid = child.oid AND att.attnum = key.attnum
     WHERE con.contype = 'f' AND child.relnamespace = 'public'::regnamespace
       AND child.relname <> ALL(%s)
     GROUP BY con.oid, child.relname, parent.relname
"""

INTRODUCTION = """\
# Data Model Diagram

The PA Compact Data System's schema as of migration `{migration}`: every table, every column, \
and every foreign key. It was generated from the database the migrations build, so it shows the \
schema as it is, not as planned. What each table and column means is in the \
[data dictionary](data-model.md).

There are two diagrams so the relationships stay legible. Together they show all {total} \
foreign keys:

1. **The domain model**: {tables} tables with their columns, and the {domain} relationships \
between them.
2. **Audit columns**: the {audit} relationships from each table's `created_by`, `updated_by`, \
or `changed_by` to `users` ([ADR-0005](../adrs/0005-data-model-conventions.md)).

Left out: the migration tool's own bookkeeping tables. The three status views, \
`v_qualifying_license_status`, `v_privilege_status`, and `v_compact_eligibility`, have no \
foreign keys; they are described under "Computed status" in the dictionary.

**Reading the relationships.** The parent is on the left and the label is the foreign-key \
column in the child.

| Notation | Meaning |
|---|---|
| `\\|\\|--o{{` | The child must have a parent; a parent has zero or more children (the column is `NOT NULL`) |
| `\\|o--o{{` | The child may have a parent (the column is nullable) |
| `\\|\\|--o\\|` | One to zero or one: the foreign-key column is unique, e.g. one SSN per practitioner |

Keys: `PK` primary key, `FK` foreign key, `UK` unique.
"""
KEEPING_IT_CURRENT = """\
## Keeping it current

A PR that adds or changes a migration regenerates this file in the same PR (constitution \
Principle XI): run `just migrate`, then `just schema-diagram`, from `engineering/api/`.
"""


def _relationship(parent: str, child: str, column: str, required: bool, unique: bool) -> str:
    parent_end = '||' if required else '|o'
    child_end = 'o|' if unique else 'o{'
    return f'    {parent} {parent_end}--{child_end} {child} : "{column}"'


def build() -> str:
    """The whole document, read from the database the settings name."""
    connection = psycopg2.connect(Settings().sync_db_url)
    with connection, connection.cursor() as cursor:
        cursor.execute(COLUMNS_QUERY, (list(BOOKKEEPING_TABLES),))
        columns = cursor.fetchall()
        cursor.execute(PRIMARY_KEYS_QUERY)
        primary_keys = set(cursor.fetchall())
        cursor.execute(UNIQUE_COLUMNS_QUERY)
        unique_columns = set(cursor.fetchall())
        cursor.execute(FOREIGN_KEYS_QUERY, (list(BOOKKEEPING_TABLES),))
        foreign_keys = cursor.fetchall()
    connection.close()

    foreign_key_columns = {
        (child, column) for child, key_columns, _, _ in foreign_keys for column in key_columns
    }
    tables: dict[str, list[str]] = {}
    for table, column, data_type in columns:
        key = (table, column)
        marks = [
            mark
            for mark, held in (
                ('PK', key in primary_keys),
                ('FK', key in foreign_key_columns),
                ('UK', key in unique_columns),
            )
            if held
        ]
        line = f'        {TYPE_NAMES.get(data_type, data_type)} {column}'
        tables.setdefault(table, []).append(f'{line} {",".join(marks)}' if marks else line)

    domain: list[str] = []
    audit: list[str] = []
    for child, key_columns, parent, required in sorted(
        foreign_keys, key=lambda k: (k[2], k[0], k[1])
    ):
        key = (child, key_columns[0])
        # One child row per parent when the column is unique, or is the child's whole primary key.
        one_to_one = len(key_columns) == 1 and (
            key in unique_columns
            or (key in primary_keys and sum(table == child for table, _ in primary_keys) == 1)
        )
        line = _relationship(parent, child, ', '.join(key_columns), required, one_to_one)
        is_audit = parent == 'users' and key_columns[0] in AUDIT_COLUMNS
        (audit if is_audit else domain).append(line)

    newest_migration = max(path.stem for path in MIGRATIONS.glob('*.sql'))
    entities = [
        line for table, lines in tables.items() for line in (f'    {table} {{', *lines, '    }')
    ]
    return '\n'.join(
        [
            INTRODUCTION.format(
                migration=newest_migration,
                total=len(domain) + len(audit),
                tables=len(tables),
                domain=len(domain),
                audit=len(audit),
            ),
            '## Domain model',
            '',
            '```mermaid',
            'erDiagram',
            *entities,
            *domain,
            '```',
            '',
            '## Audit columns',
            '',
            '```mermaid',
            'erDiagram',
            *audit,
            '```',
            '',
            KEEPING_IT_CURRENT,
        ]
    )


if __name__ == '__main__':
    DOCUMENT.write_text(build())
