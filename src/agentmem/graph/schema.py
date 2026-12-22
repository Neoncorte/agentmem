from neo4j import (
    AsyncSession,
    AsyncTransaction,
)

# Number of properties in each fulltext index below; keep in sync with the index definitions.
CHUNK_SEARCH_FIELD_COUNT = 1
ENTITY_SEARCH_FIELD_COUNT = 3
FACT_SEARCH_FIELD_COUNT = 1


async def apply_schema(session: AsyncSession, *, embedding_dimensions: int) -> None:
    """Create tenant-scoped constraints and indexes idempotently."""
    await session.execute_write(_apply_schema_tx, embedding_dimensions)


async def _apply_schema_tx(tx: AsyncTransaction, embedding_dimensions: int) -> None:
    for statement in _schema_statements(embedding_dimensions):
        await tx.run(statement)


def _schema_statements(embedding_dimensions: int) -> list[str]:
    return [
        """
        CREATE CONSTRAINT document_content_hash IF NOT EXISTS
        FOR (d:Document)
        REQUIRE (d.tenant_id, d.content_hash) IS UNIQUE
        """,
        """
        CREATE INDEX chunk_by_document IF NOT EXISTS
            FOR (c :Chunk) ON (c.tenant_id, c.document_uuid, c.index)
        """,
        """
        CREATE INDEX document_source_type IF NOT EXISTS
            FOR (d : Document) ON (d.tenant_id, d.source_type)
        """,
        """
        CREATE INDEX document_source_actor IF NOT EXISTS
            FOR (d : Document) ON (d.tenant_id, d.source_actor)
        """,
        """
        CREATE INDEX entity_aliases IF NOT EXISTS
            FOR (e:Entity) ON (e.tenant_id, e.aliases)
        """,
        """
        CREATE INDEX fact_hash IF NOT EXISTS
            FOR ()-[r:RELATES_TO]-() ON (r.tenant_id, r.fact_hash)
        """,
        f"""
        CREATE VECTOR INDEX entity_name_embedding IF NOT EXISTS
        FOR (e:Entity) ON (e.name_embedding)
        OPTIONS {{
            indexConfig: {{
                `vector.dimensions`: {embedding_dimensions},
                `vector.similarity_function`: 'cosine'
            }}
        }}
        """,
        f"""
        CREATE VECTOR INDEX fact_embedding IF NOT EXISTS
        FOR ()-[r:RELATES_TO]-() ON (r.fact_embedding)
        OPTIONS {{
            indexConfig: {{
                `vector.dimensions`: {embedding_dimensions},
                `vector.similarity_function`: 'cosine'
            }}
        }}
        """,
        """
        CREATE FULLTEXT INDEX chunk_content IF NOT EXISTS
        FOR (c:Chunk) ON EACH [c.content]
        """,
        """
        CREATE FULLTEXT INDEX entity_search IF NOT EXISTS
        FOR (e:Entity) ON EACH [e.canonical_name, e.aliases, e.summary]
        """,
        """
        CREATE FULLTEXT INDEX fact_search IF NOT EXISTS
        FOR ()-[r:RELATES_TO]-() ON EACH [r.fact]
        """,
    ]
