"""
Core dimensional models. dim_stage is materialized from definitions/stages.yml
at the start of every run — downstream SQL joins it instead of string-matching
stage names (no more ILIKE '%won%').
"""

from revops.config import PipelineTaxonomy, StageTaxonomy

DIM_STAGE_DDL = """
CREATE OR REPLACE TABLE dim_stage (
    stage_id        VARCHAR PRIMARY KEY,
    pipeline        VARCHAR NOT NULL,
    stage_name      VARCHAR NOT NULL,
    canonical_order SMALLINT NOT NULL,
    class           VARCHAR NOT NULL,
    is_open         BOOLEAN NOT NULL,
    is_won          BOOLEAN NOT NULL,
    is_lost         BOOLEAN NOT NULL,
    is_stalled      BOOLEAN NOT NULL,
    is_terminal     BOOLEAN NOT NULL,
    is_legacy       BOOLEAN NOT NULL
)
"""


def build_dim_stage(con, taxonomy: StageTaxonomy) -> int:
    """Materialize dim_stage from the stage taxonomy. Returns row count."""
    con.execute(DIM_STAGE_DDL)
    rows = [
        (
            s.id,
            pipeline,
            s.name,
            s.effective_order,
            s.cls,
            s.cls == "open",
            s.cls == "won",
            s.cls == "lost",
            s.cls == "stalled",
            s.is_terminal,
            s.legacy,
        )
        for pipeline, s in taxonomy.all_stages()
    ]
    con.executemany(
        "INSERT INTO dim_stage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows
    )
    return len(rows)


DIM_PIPELINE_DDL = """
CREATE OR REPLACE TABLE dim_pipeline (
    pipeline_name VARCHAR PRIMARY KEY,
    hubspot_id    VARCHAR NOT NULL,
    display_name  VARCHAR NOT NULL,
    is_live       BOOLEAN NOT NULL,
    stage_count   INTEGER NOT NULL,
    computed_at   TIMESTAMP DEFAULT now()
)
"""


def build_dim_pipeline(con, pipelines: PipelineTaxonomy, taxonomy: StageTaxonomy) -> int:
    """Materialize dim_pipeline (live pipelines only) from pipelines.yml."""
    con.execute(DIM_PIPELINE_DDL)
    rows = [
        (
            p.name,
            p.hubspot_id,
            p.display,
            True,
            sum(1 for _, s in taxonomy.all_stages()
                if _ == p.name and not s.legacy),
        )
        for p in pipelines.pipelines
    ]
    con.executemany(
        "INSERT INTO dim_pipeline (pipeline_name, hubspot_id, display_name, "
        "is_live, stage_count) VALUES (?, ?, ?, ?, ?)",
        rows,
    )
    return len(rows)
