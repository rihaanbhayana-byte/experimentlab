-- Saved list summaries, so the first /overview after a cold start is instant (D-063).
--
-- A derived cache, not a record: rows are replaced whenever an experiment's results are
-- recomputed. Each row carries the fingerprint of the data it was computed from
-- (store.list_fingerprints) and the revision (a hash of the API's code); a row is used only
-- when both still match, so a saved summary is never stale. Rows for experiments that no
-- longer exist are removed by purge_expired_sandboxes(), so a purged sandbox leaves nothing.

create table summary_cache (
    key          text primary key,
    fingerprint  text not null,
    revision     text not null,
    summary      jsonb not null,
    data_start   timestamptz,
    updated_at   timestamptz not null default now()
);

create or replace function purge_expired_sandboxes() returns integer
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
    -- Saved list summaries of purged experiments (they may quote a visitor's hypothesis).
    delete from summary_cache where key not in (select key from experiments);

    perform set_config('experimentlab.purge', 'off', true);
    truncate purge_ws, purge_exp;
    return n;
end
$$;
