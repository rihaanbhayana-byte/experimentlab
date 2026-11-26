-- ExperimentLab schema v2: experiment lifecycle (start/stop) and events.
--
-- Rules enforced in the database (D-016, D-017):
--   * lifecycle is append-only: at most one 'started' (only after the pre-registration is
--     locked) and one 'stopped' (only after 'started'); no updates, deletes or truncate
--   * events are accepted only while their experiment is running
--   * an exposure's variant must equal the deterministic assignment, recomputed here in
--     SQL by the same algorithm as api/assignment and sdk/ (tested on the shared vectors)
--   * event_id is the primary key, so re-sent events are idempotent (ON CONFLICT DO NOTHING)
--   * received_at is always the server's clock; events are never updated

-- ---------------------------------------------------------------------------------------
-- Lifecycle
-- ---------------------------------------------------------------------------------------

create table experiment_lifecycle (
    experiment_id bigint not null references experiments (id),
    event         text not null check (event in ('started', 'stopped')),
    at            timestamptz not null default now(),
    primary key (experiment_id, event)
);

create function experiment_lifecycle_guard_insert() returns trigger
language plpgsql as $$
begin
    new.at := now();
    if new.event = 'started' then
        if not exists (select 1 from preregistrations
                       where experiment_id = new.experiment_id and locked_at is not null) then
            raise exception 'an experiment can only start after its pre-registration is locked'
                using errcode = 'restrict_violation';
        end if;
    elsif not exists (select 1 from experiment_lifecycle
                      where experiment_id = new.experiment_id and event = 'started') then
        raise exception 'an experiment can only stop after it has started'
            using errcode = 'restrict_violation';
    end if;
    return new;
end
$$;

create trigger experiment_lifecycle_guard_insert before insert on experiment_lifecycle
for each row execute function experiment_lifecycle_guard_insert();

create trigger experiment_lifecycle_no_update_or_delete before update or delete on experiment_lifecycle
for each row execute function experimentlab_reject('experiment lifecycle is append-only');

create trigger experiment_lifecycle_no_truncate before truncate on experiment_lifecycle
for each statement execute function experimentlab_reject('truncate is not allowed');

create function experimentlab_status(eid bigint) returns text
language sql stable as $$
    select case
        when exists (select 1 from experiment_lifecycle where experiment_id = eid and event = 'stopped')
            then 'stopped'
        when exists (select 1 from experiment_lifecycle where experiment_id = eid and event = 'started')
            then 'running'
        when exists (select 1 from preregistrations where experiment_id = eid and locked_at is not null)
            then 'locked'
        else 'draft'
    end
$$;

-- ---------------------------------------------------------------------------------------
-- Assignment in SQL (third implementation of docs/assignment.md)
-- ---------------------------------------------------------------------------------------

create function experimentlab_bucket(salt text, unit_id text) returns integer
language sql immutable strict as $$
    -- Explicit parentheses: in Postgres << and | share one precedence level and associate
    -- left, so "a << 24 | b << 16" would parse as "((a << 24) | b) << 16".
    select (((get_byte(d, 0)::bigint << 24) | (get_byte(d, 1)::bigint << 16)
             | (get_byte(d, 2)::bigint << 8) | get_byte(d, 3)::bigint) % 10000)::integer
    from (select sha256(convert_to(salt || ':' || unit_id, 'UTF8')) as d) h
$$;

create function experimentlab_assign(eid bigint, unit_id text) returns text
language sql stable strict as $$
    select v.key
    from (select key, sum(weight) over (order by position) as cumulative
          from variants where experiment_id = eid) v,
         (select experimentlab_bucket(salt, unit_id) as b from experiments where id = eid) e
    where v.cumulative > e.b
    order by v.cumulative
    limit 1
$$;

-- ---------------------------------------------------------------------------------------
-- Events
-- ---------------------------------------------------------------------------------------

create table events (
    event_id      uuid primary key,
    experiment_id bigint not null references experiments (id),
    type          text not null check (type in ('exposure', 'track')),
    unit_id       text not null check (octet_length(unit_id) between 1 and 1024),
    variant       text,
    name          text check (name ~ '^[a-z][a-z0-9_]{0,63}$'),
    value         double precision check (value > '-Infinity' and value < 'Infinity'),
    latency_ms    double precision check (latency_ms >= 0 and latency_ms < 'Infinity'),
    cost_usd      double precision check (cost_usd >= 0 and cost_usd < 'Infinity'),
    quality_score double precision check (quality_score > '-Infinity' and quality_score < 'Infinity'),
    client_ts     timestamptz not null,
    received_at   timestamptz not null default now(),
    constraint events_shape check (
        (type = 'exposure' and variant is not null and name is null and value is null
             and latency_ms is null and cost_usd is null and quality_score is null)
        or (type = 'track' and variant is null and name is not null)
    )
);

create index events_exposures on events (experiment_id, unit_id) where type = 'exposure';
create index events_tracks on events (experiment_id, name, unit_id) where type = 'track';

create function events_guard_insert() returns trigger
language plpgsql as $$
declare
    status text;
    expected text;
begin
    new.received_at := now();
    status := experimentlab_status(new.experiment_id);
    if status <> 'running' then
        raise exception 'experiment % is not running (status: %)', new.experiment_id, status
            using errcode = 'restrict_violation';
    end if;
    if new.type = 'exposure' then
        expected := experimentlab_assign(new.experiment_id, new.unit_id);
        if new.variant is distinct from expected then
            raise exception 'exposure variant % does not match assignment %', new.variant, expected
                using errcode = 'check_violation';
        end if;
    end if;
    return new;
end
$$;

create trigger events_guard_insert before insert on events
for each row execute function events_guard_insert();

create trigger events_no_update before update on events
for each row execute function experimentlab_reject('events are immutable');
