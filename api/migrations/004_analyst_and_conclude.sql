-- ExperimentLab schema v4: AI analyst runs, conclude, and frozen decision memos.
--
-- Rules enforced in the database (D-036):
--   * the lifecycle gains a final 'concluded' event, allowed only after 'stopped'
--   * analyst_runs is append-only: every critique and analysis the analyst produced is
--     kept, including flagged ones (outputs that failed the number-trace check)
--   * decision_memos is append-only, one per experiment, and can only be written in the
--     same transaction that records 'concluded' (deferred check at commit)
--   * created_at is always the server's clock

-- ---------------------------------------------------------------------------------------
-- Lifecycle: concluded
-- ---------------------------------------------------------------------------------------

alter table experiment_lifecycle drop constraint experiment_lifecycle_event_check;
alter table experiment_lifecycle
    add constraint experiment_lifecycle_event_check
    check (event in ('started', 'stopped', 'concluded'));

create or replace function experiment_lifecycle_guard_insert() returns trigger
language plpgsql as $$
begin
    new.at := now();
    if new.event = 'started' then
        if not exists (select 1 from preregistrations
                       where experiment_id = new.experiment_id and locked_at is not null) then
            raise exception 'an experiment can only start after its pre-registration is locked'
                using errcode = 'restrict_violation';
        end if;
    elsif new.event = 'stopped' then
        if not exists (select 1 from experiment_lifecycle
                       where experiment_id = new.experiment_id and event = 'started') then
            raise exception 'an experiment can only stop after it has started'
                using errcode = 'restrict_violation';
        end if;
    else
        if not exists (select 1 from experiment_lifecycle
                       where experiment_id = new.experiment_id and event = 'stopped') then
            raise exception 'an experiment can only be concluded after it has stopped'
                using errcode = 'restrict_violation';
        end if;
    end if;
    return new;
end
$$;

create or replace function experimentlab_status(eid bigint) returns text
language sql stable as $$
    select case
        when exists (select 1 from experiment_lifecycle where experiment_id = eid and event = 'concluded')
            then 'concluded'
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
-- Analyst runs
-- ---------------------------------------------------------------------------------------

create table analyst_runs (
    id            bigint generated always as identity primary key,
    experiment_id bigint not null references experiments (id),
    job           text not null check (job in ('critique', 'analysis')),
    verdict       text check (verdict in ('Launch', 'Iterate', 'Kill', 'Keep collecting')),
    output        jsonb not null,
    evidence      jsonb not null,
    provider      text not null check (char_length(provider) between 1 and 40),
    model         text not null check (char_length(model) between 1 and 200),
    attempts      smallint not null check (attempts between 1 and 2),
    trace         jsonb not null,
    flagged       boolean not null,
    created_at    timestamptz not null default now()
);

create index analyst_runs_experiment on analyst_runs (experiment_id, job, id);

create function analyst_runs_guard_insert() returns trigger
language plpgsql as $$
begin
    new.created_at := now();
    return new;
end
$$;

create trigger analyst_runs_guard_insert before insert on analyst_runs
for each row execute function analyst_runs_guard_insert();

create trigger analyst_runs_no_update_or_delete before update or delete on analyst_runs
for each row execute function experimentlab_reject('analyst runs are append-only');

create trigger analyst_runs_no_truncate before truncate on analyst_runs
for each statement execute function experimentlab_reject('truncate is not allowed');

-- ---------------------------------------------------------------------------------------
-- Decision memos
-- ---------------------------------------------------------------------------------------

create table decision_memos (
    id              bigint generated always as identity primary key,
    experiment_id   bigint not null unique references experiments (id),
    analyst_run_id  bigint not null references analyst_runs (id),
    analyst_verdict text check (analyst_verdict in ('Launch', 'Iterate', 'Kill', 'Keep collecting')),
    human_decision  text not null check (human_decision in ('Launch', 'Iterate', 'Kill')),
    rationale       text not null check (char_length(btrim(rationale)) between 1 and 5000),
    decided_by      text not null check (char_length(btrim(decided_by)) between 1 and 200),
    markdown        text not null,
    sha256          text not null check (sha256 ~ '^[0-9a-f]{64}$'),
    is_simulated    boolean not null,
    created_at      timestamptz not null default now()
);

create function decision_memos_guard_insert() returns trigger
language plpgsql as $$
begin
    new.created_at := now();
    if new.sha256 <> experimentlab_sha256(new.markdown) then
        raise exception 'decision memo hash does not match its markdown'
            using errcode = 'check_violation';
    end if;
    -- Simulated is copied from the experiment, so the label can't be lost (rule 5).
    select e.is_simulated into new.is_simulated from experiments e where e.id = new.experiment_id;
    if not exists (select 1 from analyst_runs r
                   where r.id = new.analyst_run_id and r.experiment_id = new.experiment_id
                     and r.job = 'analysis') then
        raise exception 'the memo must cite an analysis run of the same experiment'
            using errcode = 'check_violation';
    end if;
    return new;
end
$$;

create trigger decision_memos_guard_insert before insert on decision_memos
for each row execute function decision_memos_guard_insert();

-- At commit: a memo exists only for a concluded experiment, so it must be written in the
-- same transaction as the 'concluded' lifecycle event.
create function decision_memos_check_concluded() returns trigger
language plpgsql as $$
begin
    if not exists (select 1 from experiment_lifecycle
                   where experiment_id = new.experiment_id and event = 'concluded') then
        raise exception 'a decision memo can only be stored when the experiment is concluded'
            using errcode = 'restrict_violation';
    end if;
    return null;
end
$$;

create constraint trigger decision_memos_check_concluded after insert on decision_memos
deferrable initially deferred
for each row execute function decision_memos_check_concluded();

create trigger decision_memos_no_update_or_delete before update or delete on decision_memos
for each row execute function experimentlab_reject('decision memos are append-only');

create trigger decision_memos_no_truncate before truncate on decision_memos
for each statement execute function experimentlab_reject('truncate is not allowed');
