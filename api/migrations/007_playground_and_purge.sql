-- Playground runs and purging expired sandboxes (docs/design.md §7.4 and §8, D-058, D-059).
--
-- Playground: a run is one visitor playing one scenario. Its events are generated on
-- demand and never stored (design.md open question 3); only the run, the visitor's
-- decision and the shared analyst answer cache are stored, all append-only.
--
-- Purge: expired visitor sandboxes are deleted by one function, purge_expired_sandboxes().
-- It sets a transaction-local flag, and every delete guard allows a delete only when that
-- flag is set AND the row belongs to a visitor workspace whose expires_at has passed.
-- Owner rows stay undeletable even with the flag set, and unexpired sandboxes are never
-- touched. Application code never sets the flag; it only calls the function.

-- ---------------------------------------------------------------------------------------
-- Purge helpers
-- ---------------------------------------------------------------------------------------

create function experimentlab_purging() returns boolean
language sql stable as $$
    select coalesce(current_setting('experimentlab.purge', true), '') = 'on'
$$;

create function experimentlab_expired_workspace(ws uuid) returns boolean
language sql stable as $$
    select exists (select 1 from workspaces
                   where id = ws and kind = 'visitor' and expires_at < now())
$$;

create function experimentlab_expired_experiment(eid bigint) returns boolean
language sql stable as $$
    select exists (select 1 from experiments e
                   where e.id = eid and experimentlab_expired_workspace(e.workspace_id))
$$;

-- Generic delete guard. tg_argv: [0] the error message, [1] the column naming the owner,
-- [2] what that column refers to: 'experiment', 'workspace' or 'run'.
create function experimentlab_guard_delete() returns trigger
language plpgsql as $$
declare
    ref text := to_jsonb(old) ->> tg_argv[1];
    allowed boolean := false;
begin
    if experimentlab_purging() and ref is not null then
        allowed := case tg_argv[2]
            when 'experiment' then experimentlab_expired_experiment(ref::bigint)
            when 'workspace' then experimentlab_expired_workspace(ref::uuid)
            when 'run' then exists (select 1 from playground_runs r where r.id = ref::uuid
                                    and experimentlab_expired_workspace(r.workspace_id))
            else false
        end;
    end if;
    if allowed then
        return old;
    end if;
    raise exception '%', tg_argv[0] using errcode = 'restrict_violation';
end
$$;

-- Replace each "no update or delete" trigger with "no update" + the purge-aware guard.
drop trigger variants_no_update_or_delete on variants;
create trigger variants_no_update before update on variants
for each row execute function experimentlab_reject('variants are immutable');
create trigger variants_guard_delete before delete on variants
for each row execute function experimentlab_guard_delete('variants are immutable', 'experiment_id', 'experiment');

drop trigger amendments_no_update_or_delete on preregistration_amendments;
create trigger amendments_no_update before update on preregistration_amendments
for each row execute function experimentlab_reject('amendments are append-only');
create trigger amendments_guard_delete before delete on preregistration_amendments
for each row execute function experimentlab_guard_delete('amendments are append-only', 'experiment_id', 'experiment');

drop trigger experiment_lifecycle_no_update_or_delete on experiment_lifecycle;
create trigger experiment_lifecycle_no_update before update on experiment_lifecycle
for each row execute function experimentlab_reject('the lifecycle log is append-only');
create trigger experiment_lifecycle_guard_delete before delete on experiment_lifecycle
for each row execute function experimentlab_guard_delete('the lifecycle log is append-only', 'experiment_id', 'experiment');

drop trigger result_views_no_update_or_delete on result_views;
create trigger result_views_no_update before update on result_views
for each row execute function experimentlab_reject('result views are append-only');
create trigger result_views_guard_delete before delete on result_views
for each row execute function experimentlab_guard_delete('result views are append-only', 'experiment_id', 'experiment');

drop trigger offline_evals_no_update_or_delete on offline_evals;
create trigger offline_evals_no_update before update on offline_evals
for each row execute function experimentlab_reject('offline evals are append-only');
create trigger offline_evals_guard_delete before delete on offline_evals
for each row execute function experimentlab_guard_delete('offline evals are append-only', 'experiment_id', 'experiment');

drop trigger analyst_runs_no_update_or_delete on analyst_runs;
create trigger analyst_runs_no_update before update on analyst_runs
for each row execute function experimentlab_reject('analyst runs are append-only');
create trigger analyst_runs_guard_delete before delete on analyst_runs
for each row execute function experimentlab_guard_delete('analyst runs are append-only', 'experiment_id', 'experiment');

drop trigger decision_memos_no_update_or_delete on decision_memos;
create trigger decision_memos_no_update before update on decision_memos
for each row execute function experimentlab_reject('decision memos are append-only');
create trigger decision_memos_guard_delete before delete on decision_memos
for each row execute function experimentlab_guard_delete('decision memos are append-only', 'experiment_id', 'experiment');

drop trigger workspaces_no_update_or_delete on workspaces;
create trigger workspaces_no_update before update on workspaces
for each row execute function experimentlab_reject('workspaces are immutable');
create trigger workspaces_guard_delete before delete on workspaces
for each row execute function experimentlab_guard_delete('workspaces are immutable', 'id', 'workspace');

-- Events had no delete guard (sandboxes never hold events: ingest rejects them). Add one,
-- so purging is the only way any event row is ever deleted.
create trigger events_guard_delete before delete on events
for each row execute function experimentlab_guard_delete('events are immutable', 'experiment_id', 'experiment');

create or replace function experiments_guard_delete() returns trigger
language plpgsql as $$
begin
    if experimentlab_purging() and experimentlab_expired_workspace(old.workspace_id) then
        return old;
    end if;
    if exists (select 1 from preregistrations p
               where p.experiment_id = old.id and p.locked_at is not null) then
        raise exception 'cannot delete an experiment with a locked pre-registration'
            using errcode = 'restrict_violation';
    end if;
    return old;
end
$$;

create or replace function preregistrations_guard_delete() returns trigger
language plpgsql as $$
begin
    if old.locked_at is not null
       and not (experimentlab_purging() and experimentlab_expired_experiment(old.experiment_id)) then
        raise exception 'locked pre-registration for experiment % cannot be deleted', old.experiment_id
            using errcode = 'restrict_violation';
    end if;
    return old;
end
$$;

-- ---------------------------------------------------------------------------------------
-- Playground
-- ---------------------------------------------------------------------------------------

create table playground_runs (
    id           uuid primary key,
    workspace_id uuid not null references workspaces (id),
    scenario     text not null check (scenario ~ '^[a-z][a-z-]{0,39}$'),
    seed         bigint not null,
    created_at   timestamptz not null default now()
);

create index playground_runs_workspace on playground_runs (workspace_id);

-- Runs belong to an unexpired visitor sandbox, at most 50 per sandbox.
create function playground_runs_guard_insert() returns trigger
language plpgsql as $$
begin
    new.created_at := now();
    perform 1 from workspaces where id = new.workspace_id for update;
    if not exists (select 1 from workspaces where id = new.workspace_id
                   and kind = 'visitor' and expires_at > now()) then
        raise exception 'playground runs belong to an unexpired visitor sandbox'
            using errcode = 'check_violation';
    end if;
    if (select count(*) from playground_runs where workspace_id = new.workspace_id) >= 50 then
        raise exception 'a sandbox holds at most 50 playground runs' using errcode = 'check_violation';
    end if;
    return new;
end
$$;

create trigger playground_runs_guard_insert before insert on playground_runs
for each row execute function playground_runs_guard_insert();
create trigger playground_runs_no_update before update on playground_runs
for each row execute function experimentlab_reject('playground runs are immutable');
create trigger playground_runs_guard_delete before delete on playground_runs
for each row execute function experimentlab_guard_delete('playground runs are immutable', 'workspace_id', 'workspace');
create trigger playground_runs_no_truncate before truncate on playground_runs
for each statement execute function experimentlab_reject('truncate is not allowed');

-- The visitor's decision: one per run, final.
create table playground_decisions (
    run_id     uuid primary key references playground_runs (id),
    decision   text not null check (decision in ('launch', 'iterate', 'kill')),
    day        integer not null check (day between 1 and 1000),
    decided_at timestamptz not null default now()
);

create trigger playground_decisions_no_update before update on playground_decisions
for each row execute function experimentlab_reject('playground decisions are final');
create trigger playground_decisions_guard_delete before delete on playground_decisions
for each row execute function experimentlab_guard_delete('playground decisions are final', 'run_id', 'run');
create trigger playground_decisions_no_truncate before truncate on playground_decisions
for each statement execute function experimentlab_reject('truncate is not allowed');

-- Analyst answers about a scenario state, shared by every visitor (a scenario's data is the
-- same for everyone), so demo traffic doesn't spend the free LLM quota twice. Append-only;
-- bounded by scenarios x days x preset prompts x revisions.
create table playground_answers (
    id         bigint generated always as identity primary key,
    scenario   text not null,
    seed       bigint not null,
    day        integer not null,
    prompt     text not null,
    revision   integer not null,
    source     text not null check (source in ('live', 'rule')),
    run        jsonb not null,
    created_at timestamptz not null default now(),
    unique (scenario, seed, day, prompt, revision)
);

create trigger playground_answers_no_update_or_delete before update or delete on playground_answers
for each row execute function experimentlab_reject('playground answers are append-only');
create trigger playground_answers_no_truncate before truncate on playground_answers
for each statement execute function experimentlab_reject('truncate is not allowed');

-- ---------------------------------------------------------------------------------------
-- The purge
-- ---------------------------------------------------------------------------------------

create function purge_expired_sandboxes() returns integer
language plpgsql as $$
declare
    n integer;
begin
    perform set_config('experimentlab.purge', 'on', true);
    create temp table if not exists purge_ws (id uuid) on commit drop;
    insert into purge_ws select id from workspaces where kind = 'visitor' and expires_at < now();
    create temp table if not exists purge_exp (id bigint) on commit drop;
    insert into purge_exp select e.id from experiments e join purge_ws w on w.id = e.workspace_id;

    delete from decision_memos where experiment_id in (select id from purge_exp);
    delete from analyst_runs where experiment_id in (select id from purge_exp);
    delete from result_views where experiment_id in (select id from purge_exp);
    delete from offline_evals where experiment_id in (select id from purge_exp);
    delete from events where experiment_id in (select id from purge_exp);
    delete from experiment_lifecycle where experiment_id in (select id from purge_exp);
    delete from preregistration_amendments where experiment_id in (select id from purge_exp);
    delete from preregistrations where experiment_id in (select id from purge_exp);
    delete from variants where experiment_id in (select id from purge_exp);
    delete from experiments where id in (select id from purge_exp);
    delete from playground_decisions
        where run_id in (select r.id from playground_runs r join purge_ws w on w.id = r.workspace_id);
    delete from playground_runs where workspace_id in (select id from purge_ws);
    delete from workspaces where id in (select id from purge_ws);
    get diagnostics n = row_count;

    perform set_config('experimentlab.purge', 'off', true);
    truncate purge_ws, purge_exp;
    return n;
end
$$;
