-- ExperimentLab schema v1: experiments, variants, pre-registrations, amendments.
--
-- Immutability is enforced HERE, not only in application code (docs/decisions.md D-010):
--   * experiments and variants can never be updated; variants can never be deleted
--   * a pre-registration is editable only while it is a draft; locking re-checks the
--     SHA-256 in the database; once locked it can never be updated or deleted
--   * amendments are append-only and hash-chained; the chain is verified on insert
--   * TRUNCATE is blocked on all four tables (it would bypass row triggers)
-- A database superuser can still disable triggers; this guards against application bugs
-- and accidental writes, not against a malicious DBA.

create table experiments (
    id           bigint generated always as identity primary key,
    key          text not null unique check (key ~ '^[a-z0-9][a-z0-9-]{0,62}$'),
    name         text not null check (char_length(name) between 1 and 200),
    salt         text not null unique check (salt ~ '^[A-Za-z0-9_-]{1,64}$'),
    -- CLAUDE.md rule 5: simulated data is tagged where it is stored.
    is_simulated boolean not null default false,
    created_at   timestamptz not null default now()
);

create table variants (
    experiment_id bigint not null references experiments (id),
    position      smallint not null check (position >= 0),
    key           text not null check (key ~ '^[a-z0-9][a-z0-9_-]{0,63}$'),
    weight        integer not null check (weight between 1 and 10000),
    primary key (experiment_id, position),
    unique (experiment_id, key)
);

create table preregistrations (
    experiment_id bigint primary key references experiments (id),
    draft         jsonb not null,
    updated_at    timestamptz not null default now(),
    locked_at     timestamptz,
    canonical     text,
    sha256        text,
    constraint preregistration_lock_fields check (
        (locked_at is null and canonical is null and sha256 is null)
        or (locked_at is not null and canonical is not null and sha256 ~ '^[0-9a-f]{64}$')
    )
);

create table preregistration_amendments (
    experiment_id   bigint not null references preregistrations (experiment_id),
    seq             integer not null check (seq >= 1),
    reason          text not null check (char_length(btrim(reason)) between 1 and 2000),
    canonical       text not null,
    sha256          text not null check (sha256 ~ '^[0-9a-f]{64}$'),
    previous_sha256 text not null check (previous_sha256 ~ '^[0-9a-f]{64}$'),
    created_at      timestamptz not null default now(),
    primary key (experiment_id, seq)
);

-- ---------------------------------------------------------------------------------------
-- Helpers
-- ---------------------------------------------------------------------------------------

create function experimentlab_sha256(t text) returns text
language sql immutable strict as $$
    select encode(sha256(convert_to(t, 'UTF8')), 'hex')
$$;

create function experimentlab_reject() returns trigger
language plpgsql as $$
begin
    raise exception '%', tg_argv[0] using errcode = 'restrict_violation';
end
$$;

-- ---------------------------------------------------------------------------------------
-- experiments: immutable rows; delete only while the pre-registration is a draft
-- ---------------------------------------------------------------------------------------

create trigger experiments_no_update before update on experiments
for each row execute function experimentlab_reject('experiments are immutable');

create function experiments_guard_delete() returns trigger
language plpgsql as $$
begin
    if exists (select 1 from preregistrations p
               where p.experiment_id = old.id and p.locked_at is not null) then
        raise exception 'cannot delete an experiment with a locked pre-registration'
            using errcode = 'restrict_violation';
    end if;
    return old;
end
$$;

create trigger experiments_guard_delete before delete on experiments
for each row execute function experiments_guard_delete();

-- ---------------------------------------------------------------------------------------
-- variants: immutable; weights must form a valid allocation at commit time
-- ---------------------------------------------------------------------------------------

create trigger variants_no_update_or_delete before update or delete on variants
for each row execute function experimentlab_reject('variants are immutable');

create function variants_check_allocation() returns trigger
language plpgsql as $$
declare
    n integer;
    total integer;
begin
    select count(*), coalesce(sum(weight), 0) into n, total
    from variants where experiment_id = new.experiment_id;
    if n < 2 or n > 20 or total <> 10000 then
        raise exception 'experiment % needs 2-20 variants with weights summing to 10000 (have %, sum %)',
            new.experiment_id, n, total using errcode = 'check_violation';
    end if;
    return null;
end
$$;

create constraint trigger variants_check_allocation after insert on variants
deferrable initially deferred
for each row execute function variants_check_allocation();

-- ---------------------------------------------------------------------------------------
-- preregistrations: drafts editable; locking verified; locked rows immutable
-- ---------------------------------------------------------------------------------------

create function preregistrations_guard_insert() returns trigger
language plpgsql as $$
begin
    if new.locked_at is not null or new.canonical is not null or new.sha256 is not null then
        raise exception 'pre-registrations must be created as drafts and locked separately'
            using errcode = 'restrict_violation';
    end if;
    return new;
end
$$;

create trigger preregistrations_guard_insert before insert on preregistrations
for each row execute function preregistrations_guard_insert();

create function preregistrations_guard_update() returns trigger
language plpgsql as $$
begin
    if old.locked_at is not null then
        raise exception 'locked pre-registration for experiment % is immutable; add an amendment instead',
            old.experiment_id using errcode = 'restrict_violation';
    end if;
    if new.experiment_id <> old.experiment_id then
        raise exception 'experiment_id cannot change' using errcode = 'restrict_violation';
    end if;
    if new.locked_at is not null then
        -- Locking: the hash must be the SHA-256 of the canonical text, and the canonical
        -- document must contain exactly the current draft.
        if new.draft is distinct from old.draft then
            raise exception 'cannot edit the draft while locking' using errcode = 'restrict_violation';
        end if;
        if new.sha256 <> experimentlab_sha256(new.canonical) then
            raise exception 'sha256 does not match canonical document' using errcode = 'check_violation';
        end if;
        if (new.canonical::jsonb -> 'preregistration') is distinct from new.draft then
            raise exception 'canonical document does not match the draft' using errcode = 'check_violation';
        end if;
    end if;
    return new;
end
$$;

create trigger preregistrations_guard_update before update on preregistrations
for each row execute function preregistrations_guard_update();

create function preregistrations_guard_delete() returns trigger
language plpgsql as $$
begin
    if old.locked_at is not null then
        raise exception 'locked pre-registration for experiment % cannot be deleted', old.experiment_id
            using errcode = 'restrict_violation';
    end if;
    return old;
end
$$;

create trigger preregistrations_guard_delete before delete on preregistrations
for each row execute function preregistrations_guard_delete();

-- ---------------------------------------------------------------------------------------
-- amendments: append-only, hash-chained to the locked pre-registration
--   sha256 = SHA-256( previous_sha256 || '\n' || canonical )
-- ---------------------------------------------------------------------------------------

create trigger amendments_no_update_or_delete before update or delete on preregistration_amendments
for each row execute function experimentlab_reject('amendments are append-only');

create function amendments_guard_insert() returns trigger
language plpgsql as $$
declare
    parent preregistrations%rowtype;
    last_seq integer;
    last_sha text;
begin
    -- Row lock on the parent serializes concurrent amendments (not an UPDATE, so the
    -- immutability trigger does not fire).
    select * into parent from preregistrations
    where experiment_id = new.experiment_id for update;
    if parent.locked_at is null then
        raise exception 'amendments require a locked pre-registration' using errcode = 'restrict_violation';
    end if;
    select seq, sha256 into last_seq, last_sha from preregistration_amendments
    where experiment_id = new.experiment_id order by seq desc limit 1;
    if new.seq <> coalesce(last_seq, 0) + 1 then
        raise exception 'amendment seq must be %', coalesce(last_seq, 0) + 1 using errcode = 'check_violation';
    end if;
    if new.previous_sha256 <> coalesce(last_sha, parent.sha256) then
        raise exception 'amendment does not chain to the previous hash' using errcode = 'check_violation';
    end if;
    if new.sha256 <> experimentlab_sha256(new.previous_sha256 || E'\n' || new.canonical) then
        raise exception 'amendment sha256 does not match its chain input' using errcode = 'check_violation';
    end if;
    if (new.canonical::jsonb -> 'experiment') is distinct from (parent.canonical::jsonb -> 'experiment') then
        raise exception 'amendments cannot change the experiment key, salt or variants'
            using errcode = 'check_violation';
    end if;
    return new;
end
$$;

create trigger amendments_guard_insert before insert on preregistration_amendments
for each row execute function amendments_guard_insert();

-- ---------------------------------------------------------------------------------------
-- No TRUNCATE (it bypasses row-level triggers)
-- ---------------------------------------------------------------------------------------

create trigger experiments_no_truncate before truncate on experiments
for each statement execute function experimentlab_reject('truncate is not allowed');
create trigger variants_no_truncate before truncate on variants
for each statement execute function experimentlab_reject('truncate is not allowed');
create trigger preregistrations_no_truncate before truncate on preregistrations
for each statement execute function experimentlab_reject('truncate is not allowed');
create trigger amendments_no_truncate before truncate on preregistration_amendments
for each statement execute function experimentlab_reject('truncate is not allowed');
