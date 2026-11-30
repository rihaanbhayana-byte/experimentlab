-- Personal sandboxes (docs/design.md §7, D-050).
--
-- Every experiment belongs to a workspace: the one `owner` workspace (admin token) or a
-- `visitor` sandbox (a random token kept in the browser; only its SHA-256 is stored here).
-- Existing experiments join the owner workspace through the column default: ADD COLUMN
-- with a constant default rewrites no rows, so the immutability triggers never fire.
--
-- Rules enforced here, where the data is stored:
--   * sandbox experiments are always is_simulated (CLAUDE.md rule 5): no real-user data
--   * a sandbox holds at most 5 experiments
--   * ingested events are rejected for sandbox experiments (real traffic can't land there)
--   * workspaces are immutable and undeletable, and an experiment can't change workspace
--     (experiments_no_update already rejects every update)
-- Purging expired sandboxes is not part of this migration (design.md §7.4, Part 3).

create table workspaces (
    id           uuid primary key,
    kind         text not null check (kind in ('owner', 'visitor')),
    token_sha256 text unique check (token_sha256 ~ '^[0-9a-f]{64}$'),
    created_at   timestamptz not null default now(),
    expires_at   timestamptz,
    constraint workspaces_shape check (
        (kind = 'owner' and token_sha256 is null and expires_at is null)
        or (kind = 'visitor' and token_sha256 is not null and expires_at is not null)
    )
);

create unique index workspaces_one_owner on workspaces ((true)) where kind = 'owner';

insert into workspaces (id, kind) values ('00000000-0000-0000-0000-000000000000', 'owner');

create trigger workspaces_no_update_or_delete before update or delete on workspaces
for each row execute function experimentlab_reject('workspaces are immutable');

create trigger workspaces_no_truncate before truncate on workspaces
for each statement execute function experimentlab_reject('workspaces are immutable');

alter table experiments
    add column workspace_id uuid not null default '00000000-0000-0000-0000-000000000000'
    references workspaces (id);

create index experiments_workspace on experiments (workspace_id);

create function experiments_sandbox_insert() returns trigger
language plpgsql as $$
declare
    ws_kind text;
begin
    -- Lock the workspace row so concurrent inserts can't both pass the limit.
    select kind into ws_kind from workspaces where id = new.workspace_id for update;
    if ws_kind = 'visitor' then
        new.is_simulated := true;
        if (select count(*) from experiments where workspace_id = new.workspace_id) >= 5 then
            raise exception 'a sandbox holds at most 5 experiments' using errcode = 'check_violation';
        end if;
    end if;
    return new;
end
$$;

create trigger experiments_sandbox_insert before insert on experiments
for each row execute function experiments_sandbox_insert();

create function events_reject_sandbox() returns trigger
language plpgsql as $$
begin
    if exists (select 1 from experiments e join workspaces w on w.id = e.workspace_id
               where e.id = new.experiment_id and w.kind = 'visitor') then
        raise exception 'sandbox experiment % does not accept ingested events', new.experiment_id
            using errcode = 'restrict_violation';
    end if;
    return new;
end
$$;

create trigger events_reject_sandbox before insert on events
for each row execute function events_reject_sandbox();
