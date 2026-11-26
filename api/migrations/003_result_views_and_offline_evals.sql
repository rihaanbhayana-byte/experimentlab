-- ExperimentLab schema v3: result views (peeking log) and offline eval results.
--
-- Rules enforced in the database (D-025):
--   * result_views is append-only. A view is logged only while the experiment is
--     running: those are the interim looks the peeking check counts. viewed_at is the
--     server's clock.
--   * offline_evals is append-only and can only be written before the experiment starts,
--     so offline predictions can't be adjusted after online data exists. Each row names a
--     treatment variant of the same experiment.

-- ---------------------------------------------------------------------------------------
-- Result views
-- ---------------------------------------------------------------------------------------

create table result_views (
    id            bigint generated always as identity primary key,
    experiment_id bigint not null references experiments (id),
    n_units       integer not null check (n_units >= 0),
    viewed_at     timestamptz not null default now()
);

create index result_views_experiment on result_views (experiment_id);

create function result_views_guard_insert() returns trigger
language plpgsql as $$
begin
    new.viewed_at := now();
    if experimentlab_status(new.experiment_id) <> 'running' then
        raise exception 'result views are only logged while the experiment is running'
            using errcode = 'restrict_violation';
    end if;
    return new;
end
$$;

create trigger result_views_guard_insert before insert on result_views
for each row execute function result_views_guard_insert();

create trigger result_views_no_update_or_delete before update or delete on result_views
for each row execute function experimentlab_reject('result views are append-only');

create trigger result_views_no_truncate before truncate on result_views
for each statement execute function experimentlab_reject('truncate is not allowed');

-- ---------------------------------------------------------------------------------------
-- Offline evals
-- ---------------------------------------------------------------------------------------

create table offline_evals (
    id            bigint generated always as identity primary key,
    experiment_id bigint not null,
    variant       text not null,
    metric_key    text not null check (metric_key ~ '^[a-z][a-z0-9_]{0,63}$'),
    eval_name     text not null check (char_length(btrim(eval_name)) between 1 and 200),
    offline_delta double precision not null
        check (offline_delta > '-Infinity' and offline_delta < 'Infinity'),
    offline_se    double precision not null check (offline_se >= 0 and offline_se < 'Infinity'),
    same_scale    boolean not null,
    created_at    timestamptz not null default now(),
    foreign key (experiment_id, variant) references variants (experiment_id, key)
);

create index offline_evals_experiment on offline_evals (experiment_id);

create function offline_evals_guard_insert() returns trigger
language plpgsql as $$
begin
    new.created_at := now();
    if experimentlab_status(new.experiment_id) not in ('draft', 'locked') then
        raise exception 'offline evals can only be added before the experiment starts'
            using errcode = 'restrict_violation';
    end if;
    if exists (select 1 from variants
               where experiment_id = new.experiment_id and key = new.variant and position = 0) then
        raise exception 'offline evals compare a treatment with the control; % is the control',
            new.variant using errcode = 'check_violation';
    end if;
    return new;
end
$$;

create trigger offline_evals_guard_insert before insert on offline_evals
for each row execute function offline_evals_guard_insert();

create trigger offline_evals_no_update_or_delete before update or delete on offline_evals
for each row execute function experimentlab_reject('offline evals are append-only');

create trigger offline_evals_no_truncate before truncate on offline_evals
for each statement execute function experimentlab_reject('truncate is not allowed');
