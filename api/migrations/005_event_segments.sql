-- ExperimentLab schema v5: versioned events with an optional exposure segment (D-038).
--
-- Wire schema version 1 is the original format. Version 2 adds `segment` on exposure
-- events: a low-cardinality label (e.g. "mobile", "free_plan"), never an identifier.
-- Existing rows are version 1 with no segment. The column default keeps old writers
-- (SDKs that don't send a version) valid.

alter table events
    add column schema_version smallint not null default 1
        check (schema_version in (1, 2)),
    add column segment text
        check (segment ~ '^[a-z0-9][a-z0-9_-]{0,31}$'),
    add constraint events_segment_shape check (
        segment is null or (type = 'exposure' and schema_version >= 2)
    );

-- Segment breakdowns read each unit's first exposure.
create index events_exposure_segments on events (experiment_id, unit_id, client_ts)
    where type = 'exposure' and segment is not null;
